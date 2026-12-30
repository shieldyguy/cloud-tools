# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""astar (github.com/shieldyguy/astar-router) is the house's own router: a
placed board in, the routed board out, in seconds. This is its door and
nothing more: the route, then KiCad's refill and DRC on what it wrote.

Pours first. Ground and each rail of the circuit file's power line has its
pour drawn on the board before the route; astar reads the pours, routes into
and across them, and wires nothing a pour joins. It draws none.

    pcb pour BOARD --add GND In1.Cu                   a plane: the whole outline
    pcb pour BOARD --add +5V In2.Cu --rect X,Y,W,H    a region; several nets share a layer
    pcb astar BOARD                                   every net not yet joined is routed; copper the board has is kept
    pcb reroute BOARD NET ... | --part REF | --block NAME   a routed board: those nets lifted and routed again, the rest kept
    pcb shift BOARD --part REF --by DX,DY | --again NET     a routed board: a part moved with its copper, or nets laid again, by astar move

The verb's order: the exposed pads' vias; the tap runs, laid by pcb; the
route; KiCad's refill and DRC; then every near pair read on the routed
board. Each bypass pair is stated to astar as --bypass CAP.PAD=REF.PIN,
capacitor first, a capacitor on two pins once a pin: astar lays the track
from the pin to its capacitor (pcb lays none: astar lays nothing for a
pair the board joins already), the net goes on from the capacitor's pad,
so the rail's via stands at the capacitor, and astar's `astar: bypass:`
lines name a pair with no track of its own and why. Every other near pair of the
circuit file goes to astar as --near PAD=TO, a pair with a pad on each
side of the board or a through-hole pad among them, and astar lays every
via to a pour. Lines count the pairs (laid by pcb, given to astar, the
links of the near lines that are no pair: ground, a net with a pour, twin
pins of one part, a pair's net, a tapped pin) and the tap runs laid. A
placed board is routed as far as it goes: a pair that is not a short
track and an exposed pad no via fits in are named and the route goes on.
A caller's own --bypass pairs are stated with pcb's, a pair named by both
once. An astar with no --bypass: pcb lays each bypass cap's track to its pin
and a via beside the cap before the route, and an `astar: order:` line
says so. pcb free and pcb guide state the same pairs; astar scoot takes none.

    pcb astar BOARD --moves              pcb's flag: after the route, lines on the bypass capacitors from the route's own
                                         plan: each chip side's parts against its pin row, each pair with no pour under
                                         its pads, each pair's track and loop. Nothing is moved (pcb/pcb/astar_moves.py)
    pcb astar BOARD --lay-first          pcb's flag, not astar's: the near runs, a via beside each bypass cap and a via
                                         to its pour beside every other pad of a poured net laid by pcb before the route,
                                         fixed copper to it; the sections from "Then the near runs" to the plane vias are this order
    pcb astar BOARD --near PAD=TO,...    the caller's own pairs for astar: the --lay-first order runs, and a line says so

    pcb astar BOARD --nets 'SPI_*,CLK'   those nets only (--except: all but those)
    pcb astar BOARD --route-on 'CLK*=B.Cu'   a net's tracks kept to layers
    pcb astar BOARD --tracks VBUS        a power net or a ground with no pour, routed as a track
    pcb astar BOARD --drops GND          a block alone: a via per ground pad, no pour (its ground is its host's)

A net of the power line or a ground, of three pads or more, with no pour on
the board stops the verb before anything is laid, exit 2, the board as it
was: the line names the net and `pcb pour BOARD --add NET LAYER`. --tracks,
--drops, and a net --nets or --except leaves out are let through.

Every flag after BOARD but --lay-first is astar's own, passed as it is;
`astar` alone prints them all. With nets left open the next: line gives the
`pcb free BOARD --pin PADS` command for the open pads, which carries those
flags; the verb does not run it. astar's sizes are mm. Its rules are the board's: the net
classes and minimums of NAME.kicad_pro, the unconditioned rules of
NAME.kicad_dru. It writes no fill, so the board is refilled by KiCad
before it is judged, and the DRC printed is `pcb drc`'s.

Exposed pads go first, the house way: a part whose exposed pad is on a
net and has no via yet gets `pcb thermal` (its open vias, its paste cut
into windows clear of them) before the route, and astar, finding the pad
already down to its plane, puts no via of its own in it. The pad's net is
any net: the vias are that net's, to its pour where it has one. A pour of
another net is in no via's way (KiCad's fill stands off the via); another
net's pad, track or via within the clearance is, and that via is dropped.
Where no spot of the box fits, the pad's centre is tried. A pad no via fits
in is named (`astar: thermal: U31.9 (-5VA) has no via: ...`), there and
again in the last lines, and gets none. Its whole say is in
build/pcb/NAME.astar-thermal.log.

Under --lay-first. Then the near runs, as the chains lay them (pcb wire --near --gate): each
`near` and `tap` line of the circuit file as short straight top copper, an
L or one 45, before astar puts any plane via down; a pair with a pad on
each side of the board as a via beside one of the two pads and a run on
each side (pcb wire --help has the rule). On a net with a pour, as on
ground, a near line is placement only, but for its bypass pair. Why: a decoupling cap
placed at its pin needs the short line joining them; left to astar, a
plane rail gets a via at the pin and another at the cap and no track
between. Every run that lies is laid. A run that will not lie is left to
astar as an ordinary connection of its net, and named twice: before the
route with what stood in its way (the pads, a run laid before it in the
pass, the edge), and in the last lines with the copper astar gave it,

    astar: near: C124.1 -> U24.4 (AIN2N) routed by astar, not as a near run: 9.31 mm of copper through 2 via(s) for a 6.68 mm gap, 1.4x; in the near run's way: ...

measured pad centre to pad centre along the net's tracks and vias; a pair
no track joins says so (not joined, or each at its pour on its own). Twin
pins on one part and ground pads are astar's and are no finding. With
--nets or --except only those nets' runs are laid. Copper already on the
board is kept: a pair whose pads both carry copper is left as it is, and a
run only that copper blocks is astar's and is named with the rest. A tap's
fence comes off after the route. No circuit file, or no near lines in it:
one line, and the route goes on. `pcb report BOARD` rule 8 is this same
pass on a scratch copy (near_runs): the report and the router name the
same runs.

Under --lay-first, or with an astar that takes no --bypass: a via at each bypass cap's rail pad, on a rail with a pour, beside the
pad before the pin (the author 12/15, "the VIA should strongly prefer the cap over
the pin itself"): astar drops a plane via from wherever along the near run is
cheapest, the pin's end included (the plotter's U3.6), and none where the copper
already reaches one, so the via laid first decides.

Under --lay-first, the plane vias, `pcb via`'s, for every net with a pour: a via to its
pour beside each surface pad that no copper serves yet, tied to its pad by
a stub, ground's as a rail's, on any stackup. astar takes a via with no
copper to a pad as no pad's and lays the pad a track and a via of its own:
the g474's 41 ground vias, bare on four layers (12/18), left 33 joined to
nothing. A bypass pin its
near run joins to its cap takes none: the cap's via is its via. A pad with
no room for one is the router's. No via is laid in the mouth of another
net's fine-pitch pin, the first 0.85 mm straight out of its tip (astar's own
rule for a via; one laid before the route is fixed copper to it): the pad's
via stands at its next spot and the line names pad and pin,

    astar: via: 1 laid clear of a fine-pitch pin's way out, not at the spot nearest its pad: U3.2 (J1.A6)

`pcb via BOARD NET` by hand before the verb lays the same vias; a pad that
has one gets no second. Its whole say is in build/pcb/NAME.astar-via.log.

The route ends with an `astar: look:` line for each classed net laid
under its class width, 1 mm of it or more (netcheck.thin_lines, what `pcb
widths` flags): astar's own line calls such a run a stub at a pad.

The board is kept first as build/pcb/NAME.before-astar.kicad_pcb, and
astar's plan and its log go beside it (NAME.astar-plan.json,
NAME.astar.log), with NAME.astar-findings.json: the near runs left to
astar (pad, mate, net, why, gap_mm, copper_mm, vias, long), the exposed
pads without a via, the nets KiCad's DRC finds open, the exit code and
the flags given (but --nets and --except) beside them. The last line says which
it was: `routed with findings (exit N): 12 near run(s) left to astar, 9
routed long (over 1.5x the gap + 0.2 mm, or by no track); 1 exposed pad(s)
without a via`, or `every near run laid as a near run, every exposed pad
with its vias`.

The exit, first that holds: astar's own when it is not 0 (1 nets open, its
`open:` lines name what is in the way; 3 a stub at a pad narrower than its
net under --strict; 5 joined but KiCad will fault what astar could not
help: a rule it did not read, a short the board came with); 6 every net
joined and a near pair is not a short track, a tap run was left to astar,
or an exposed pad has no via; else
the DRC's. On 2 (the board could not be read, or a net has no pour) and 4
(astar's own check faults its plan) the board is left as it was.

What stops the verb before it routes: no such board or not a .kicad_pcb, no
astar binary, a flag that is the verb's to give (-o, --plan, --scene), a
power net or a ground of three pads or more with no pour (above), a circuit
file that cannot be read (a class line in mm). Everything else is routed
and said.

Installed by the astar-router repo's ./install.sh (~/.local/bin/astar);
$ASTAR names another binary.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def binary() -> str | None:
    """$ASTAR, astar on PATH, ~/.local/bin/astar: the first that is a file."""
    for cand in (os.environ.get("ASTAR"), shutil.which("astar"), str(Path.home() / ".local" / "bin" / "astar")):
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def exposed(board: Path, only: set[str] | None = None, pads: frozenset | None = None) -> list[str]:
    """The parts with an exposed pad on a net (power.exposed_parts) and no via in
    it yet: the ones `pcb thermal` has still to do. `only`: the parts whose exposed pad is on one of
    those nets. `pads` (REF.PIN ...): the parts whose exposed pad is one of those (pcb reroute: the pads
    of the nets it lifted and of the parts it was given)."""
    from . import kicad, power
    b = kicad.load(board)
    in_pad = lambda ref: any(power._on_pad(q, x, y) for x, y, _d in (b.via_holes or []) for q in power.thermal_pad(b.component(ref)))
    mine = lambda ref: ((only is None or any(b.nets.get(q.net, "") in only for q in power.thermal_pad(b.component(ref))))
                        and (pads is None or any(f"{ref}.{q.number}" in pads for q in power.thermal_pad(b.component(ref)))))
    return [ref for ref in power.exposed_parts(b) if mine(ref) and not in_pad(ref)]


def _flag(args: list[str], name: str) -> str | None:
    """The value astar's own flag NAME carries in ARGS (`--nets X` or `--nets=X`), else None."""
    for i, x in enumerate(args):
        if x == name and i + 1 < len(args):
            return args[i + 1]
        if x.startswith(name + "="):
            return x.split("=", 1)[1]
    return None


def _without(args: list[str], name: str) -> list[str]:
    """ARGS less astar's flag NAME and its value (`--bypass X` or `--bypass=X`)."""
    out, skip = [], False
    for x in args:
        if skip:
            skip = False
        elif x == name:
            skip = True
        elif not x.startswith(name + "="):
            out.append(x)
    return out


def taps_read(board: Path) -> list:
    """The circuit file's taps on this board (taps.read), and a line for each the board cannot place."""
    from . import taps as _taps
    got, notes = _taps.read(board)
    for n in notes:
        print(f"astar: near: tap: {n}")
    return got


def pair_nets(board: Path) -> list[str]:
    """The differential pairs' nets the near runs leave alone: astar lays a pair side by side only where
    the board carries no track of it, and a near run to the connector's clamp cost the dock's USB its pair
    (12/15). A pair of two pads a net (a charge pump's flying cap) is the near run's: it is whole in one."""
    from . import house, kicad
    b = kicad.load(board)
    pads: dict[str, int] = {}
    for c in b.components:
        for p in c.pads:
            n = b.nets.get(p.net, "")
            pads[n] = pads.get(n, 0) + 1
    return sorted(n for pr in house.diff_pairs([n for n in b.nets.values() if n], board) if max(pads.get(x, 0) for x in pr) > 2 for n in pr)


def thermal(board: Path, log: Path | None, say=print, only: set[str] | None = None, pads: frozenset | None = None) -> list[dict]:
    """pcb thermal on every part whose exposed pad is on a net and has no via in it yet: its vias where
    they fit, its paste windowed off them. The pads no via fits in, a dict each (pad, net, why): named,
    and the route goes on. Its whole say goes to LOG."""
    import contextlib
    import io
    from . import cli
    todo = exposed(board, only, pads)
    if not todo:
        return []
    # no box and no via named: each pad takes what its paste has room for, as pcb thermal by hand does
    ns = argparse.Namespace(file=board, refs=todo, grid=None, pitch=None, paste_gap=0.15, width=0.3, clearance=0.2, net=None,
                            via=None, drill=None, o=None, quiet=True)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            cli._copper(ns, "thermal")
        bare = [{"pad": pad, "net": net, "why": why} for pad, net, why in ns.bare]
    except SystemExit as e:
        # pcb thermal wrote nothing: every pad it was asked for is without its vias, and says why
        buf.write(f"{e}\n")
        bare = [{"pad": ref, "net": "", "why": f"pcb thermal stopped: {e}"} for ref in todo]
    if log is not None:
        log.write_text(buf.getvalue())
    done = next((l.strip() for l in buf.getvalue().splitlines() if l.strip().endswith("written")), "")
    say(f"astar: thermal: {done.split(', ')[1] if ', ' in done else '0 via(s)'} in the exposed pads of {len(todo)} part(s)"
        + (f"; {len(bare)} pad(s) no via fits in" if bare else ""))
    for e in bare:
        say(f"astar: thermal: {e['pad']}{' (' + e['net'] + ')' if e['net'] else ''} has no via: {e['why']}")
    return bare


def near(board: Path, args: list[str], log: Path | None, say=print, pads: frozenset | None = None, bypass_only: bool = False, taps: dict | None = None, taps_only: bool = False) -> tuple[list[dict], list[str]]:
    """The circuit file's near and tap runs laid on the board first, by pcb wire --near (the chains' step
    6): (the runs that would not lie, the tapped pins fenced for the route). Every run that lies is laid;
    one that does not is the router's, an ordinary connection of its net, and comes back as a dict (pad,
    mate, net, why: what stood in its way). Only the nets astar is asked to route; a pair whose pads both
    carry copper already is left as it is. `pads` (REF.PIN ...): only the runs with an end among those
    are laid (pcb reroute). `bypass_only`: the tap runs, laid and fenced, and each bypass cap's run to
    its pin; no other near line is laid (they are astar's, --near). `taps_only`: the tap runs, laid and
    fenced, and no pair at all (the bypass pairs are astar's too, --bypass). Its whole say goes to LOG; the lines said are the count and every run not
    laid."""
    import contextlib
    import io
    from . import cli
    if not cli.circuit_file(board):
        say(f"astar: no circuit file for {board.name}: no near runs laid first")
        return [], []
    left = [] if "pairs" in (_flag(args, "--skip") or "") else pair_nets(board)
    if left:
        say(f"astar: near: {' '.join(left)} left whole for the router's pair")
    ns = argparse.Namespace(file=board, o=board, near=True, easy=False, skip=None, only=None, clearance=None,
                            gate=False, collect=True, nets=_flag(args, "--nets"),
                            except_nets=",".join([x for x in [_flag(args, "--except")] if x] + left) or None, kept=True, quiet=True,
                            bypass=True, among=pads, bypass_only=bypass_only, taps_only=taps_only)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            cli._wire_near(ns)
    except SystemExit as e:
        if "no `near` or `tap` lines" not in str(e):
            raise
        say("astar: the circuit file has no near or tap lines: none laid first")
        return [], []
    if log is not None:
        log.write_text(buf.getvalue())
    said = buf.getvalue().splitlines()
    for line in said:
        if "twin pins" in line or "run(s) laid" in line:
            say("astar: near: " + line.strip().split(". next:")[0])
    for e in ns.left:
        say(f"astar: near: {e['pad']} -> {e['mate']} ({e['net']}) does not lie, left to the router: {e['why']}")
    fenced = next((l.split(": ", 1)[1].split(";")[0].split() for l in said if "tap(s) fenced" in l), [])
    if taps is not None:
        # the pass's own account of the taps: the pins whose run it laid, and those it could not with why
        taps["laid"], taps["left"] = list(getattr(ns, "tap_laid", [])), dict(getattr(ns, "tap_left", {}))
    return ns.left, fenced


def near_runs(board: Path, args: list[str] | tuple = ()) -> list[dict]:
    """The near runs `pcb astar BOARD` will not lay on the board as it stands: the verb's own steps before
    its route (the exposed pads' vias, then the near pass), run on a scratch copy in build/pcb that is
    removed after; the board is not written. pcb report's rule 8 is this list, so the report and the
    router name the same runs. A dict each: pad, mate, net, why."""
    from . import cli
    board = Path(board).resolve()
    if not cli.circuit_file(board):
        return []                                            # no circuit file: no near lines, no pass
    # a run folder of the design, the board under its own name: the circuit file, the classes and the rules
    # are found from it as from the board (cli.circuit_file, kicad.rules)
    run = cli._work(board) / f"near-check-{os.getpid()}"
    run.mkdir(parents=True, exist_ok=True)
    scratch = run / board.name
    mine = [scratch, run / f"{board.stem}.before-thermal.kicad_pcb"]
    shutil.copyfile(board, scratch)
    for sib in board.parent.glob(f"{board.stem}.kicad_*"):
        if sib.suffix in (".kicad_pro", ".kicad_dru"):       # the classes, the minimums and the rules the pass reads
            mine.append(run / sib.name)
            shutil.copyfile(sib, mine[-1])
    quiet = lambda *_a, **_k: None
    try:
        thermal(scratch, None, say=quiet)
        return near(scratch, list(args), None, say=quiet)[0]
    finally:
        for f in mine:
            f.unlink(missing_ok=True)
        try:
            run.rmdir()
        except OSError:
            print(f"astar: near: {run} is not empty and is left there", file=sys.stderr)


def copper_run(b, net: int, a, z) -> tuple[float, int] | None:
    """The least copper from pad A to pad Z of one net along its tracks and vias on the board: (mm along
    the centre lines, the vias on that way); None where no track joins them (an open net, or two pads a
    pour alone joins). A via costs nothing; a track is joined where an end lies on a pad, a via or another
    track's copper."""
    import heapq
    import math
    segs = []                                   # (a, b, layer, half width)
    vias: dict[tuple, tuple] = {}
    for t in b.traces:
        if t.net != net:
            continue
        for (ax, ay, lay, wd, _s), (bx, by, *_r) in zip(t.points, t.points[1:]):
            if math.dist((ax, ay), (bx, by)) < 1e-6:
                vias.setdefault((round(ax, 4), round(ay, 4)), (ax, ay, wd / 2))
            else:
                segs.append(((ax, ay), (bx, by), lay, wd / 2))
    edges: dict = {}

    def link(u, v, d):
        edges.setdefault(u, []).append((v, d))
        edges.setdefault(v, []).append((u, d))

    def on(pad, lay):
        return pad.side == "Both" or (pad.side == "Top") == (lay == 0)

    # the points a track can be joined at: the pads' centres, the vias, every track end
    pts = []                                    # (node, (x, y), layers or None for all, reach)
    for name, pad in (("A", a), ("Z", z)):
        pts.append((name, (pad.x, pad.y), pad, max(pad.style.width, pad.style.height or pad.style.width) / 2))
    for k, (x, y, r_) in enumerate(vias.values()):
        pts.append((("v", k), (x, y), None, r_))
    for k, (p0, p1, lay, half) in enumerate(segs):
        for e, q in enumerate((p0, p1)):
            pts.append((("e", k, e), q, lay, half))
    for k, (p0, p1, lay, half) in enumerate(segs):
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(dx, dy)
        hits = []
        for node, q, where, reach in pts:
            if hasattr(where, "side"):
                if not on(where, lay):
                    continue
            elif where is not None and where != lay:
                continue
            t = max(0.0, min(1.0, ((q[0] - p0[0]) * dx + (q[1] - p0[1]) * dy) / (L * L)))
            off = math.dist(q, (p0[0] + t * dx, p0[1] + t * dy))
            if hasattr(where, "side"):
                from .cli import _seg_pad_copper_gap
                if off > reach + half or _seg_pad_copper_gap(p0, p1, where) >= half:
                    continue
            elif off > reach + half:
                continue
            hits.append((t * L, off, node))
        hits.sort(key=lambda h: h[0])
        spine = [("s", k, i) for i in range(len(hits))]
        for i, (at, off, node) in enumerate(hits):
            link(spine[i], node, off)
            if i:
                link(spine[i - 1], spine[i], at - hits[i - 1][0])
    from .power import _on_pad
    for name, pad in (("A", a), ("Z", z)):
        for k, (x, y, _r) in enumerate(vias.values()):
            if _on_pad(pad, x, y):
                link(name, ("v", k), math.dist((x, y), (pad.x, pad.y)))
    best, back, heap = {"A": 0.0}, {}, [(0.0, 0, "A")]
    n = 0
    while heap:
        d, _n, u = heapq.heappop(heap)
        if u == "Z":
            through = 0
            while u != "A":
                through += u[0] == "v"
                u = back[u]
            return d, through
        if d > best.get(u, math.inf):
            continue
        for v, w_ in edges.get(u, ()):
            if d + w_ < best.get(v, math.inf):
                best[v], back[v] = d + w_, u
                n += 1
                heapq.heappush(heap, (d + w_, n, v))
    return None


NEAR_STRETCH, NEAR_SLACK = 1.5, 0.2            # the near pass's bound on a run: 1.5x its gap and 0.2 mm (cli._wire_near)


def measured(board: Path, left: list[dict]) -> list[dict]:
    """Each near run the pass left to the router, read on the routed board: its gap (pad centre to pad
    centre), the router's copper for it (copper_run) and what that says: joined and how long, joined by
    the net's pour alone, or not joined."""
    import math
    from . import kicad, route
    if not left:
        return []
    b = kicad.load(board)
    pours = {q.net for q in b.pours}
    out = []
    for e in left:
        pa, pz = route.find_pad(b, e["pad"])[1], route.find_pad(b, e["mate"])[1]
        gap = math.dist((pa.x, pa.y), (pz.x, pz.y))
        got = copper_run(b, pa.net, pa, pz)
        run, vias = got if got else (None, 0)
        if run is not None:
            long = run > NEAR_STRETCH * gap + NEAR_SLACK
            how = (f"{run:.2f} mm of copper" + (f" through {vias} via(s)" if vias else "")
                   + (f" for a {gap:.2f} mm gap, {run / gap:.1f}x" if gap > 1e-6 else ", pad over pad"))
        elif pa.net in pours:
            long, how = True, f"no track between them, a {gap:.2f} mm gap: each reaches the {e['net']} pour on its own"
        else:
            long, how = True, f"not joined, a {gap:.2f} mm gap"
        out.append({**e, "gap_mm": round(gap, 3), "copper_mm": None if run is None else round(run, 3), "vias": vias, "long": long, "routed": how})
    return out


def flags(args: list[str]) -> list[str]:
    """ARGS without --nets and --except (and --taps, --near and --bypass, which the circuit file gives each time) and their values: the flags a route of this board carries whatever
    nets it is asked for (--tracks, --route-on, --drops, --skip). The findings file keeps them, and pcb
    reroute gives them to astar again."""
    out, skip = [], False
    for x in args:
        if skip:
            skip = False
        elif x in ("--nets", "--except", "--taps", "--near", "--bypass"):
            skip = True
        elif not x.startswith(("--nets=", "--except=", "--taps=", "--near=", "--bypass=")):
            out.append(x)
    return out


def taps_flag(board: Path, args: list[str], usage: str) -> list[str]:
    """ARGS with the circuit file's tap lines stated to astar (--taps PIN=PAD,...), for an astar whose
    usage has --taps and a caller that gave none: a tapped pin gets no tie, and where its run stands no
    via and nothing else of its net."""
    if _flag(args, "--taps") is not None or "--taps" not in usage:
        return list(args)
    from . import cli as _cli, taps as _taps
    tapped = _taps.read(board)[0] if _cli.circuit_file(board) else []
    return [*args, "--taps", ",".join(f"{t.pin}={t.pad}" for t in tapped)] if tapped else list(args)


def pair_flags(board: Path, args: list[str], usage: str, pairs: list[dict], pads: frozenset | None = None, b=None) -> tuple[list[str], list[str]]:
    """ARGS with the circuit file's pairs (`wanted`) stated to astar: every bypass pair of the nets asked
    for as --bypass CAP.PAD=REF.PIN, capacitor first, a cap on a tapped pin too, a caller's own pairs
    with them and a pair named by both once; every other pair as --near PAD=TO. An astar whose usage has
    no --bypass gets every pair as --near. (the args, the bypass pairs stated). `pads` (REF.PIN ...):
    only the bypass pairs with an end among those. `b`: the board as loaded. pcb astar's route and pcb
    shift's move take their pairs from here."""
    from . import cli as _cli, kicad as _kicad
    b = _kicad.load(board) if b is None else b
    want = _asked(args)
    pad_net = {f"{c.ref}.{q.number}": b.nets.get(q.net, "") for c in b.components for q in c.pads}
    stated = [f"{c}={q}" for c, q in _cli._bypass_pairs(board, b)
              if want(pad_net.get(c, "")) and (pads is None or {c, q} & pads)]
    near_only = [e for e in pairs if e["kind"] != "bypass"]
    args = list(args)
    if "--bypass" in usage:
        own = [x for x in (_flag(args, "--bypass") or "").split(",") if x]
        stated = list(dict.fromkeys(own + stated))
        args = _without(args, "--bypass")
        if stated:
            args = [*args, "--bypass", ",".join(stated)]
    else:
        near_only = pairs                      # (astar lays nothing where the board joins the two already)
    if near_only:
        args = [*args, "--near", ",".join(f"{e['pad']}={e['mate']}" for e in near_only)]
    return args, stated


def in_way(lines: list[str], names: set[str]) -> dict[str, list[str]]:
    """Per net astar left open, the nets its `astar: open:` line names in the way (`the nearest way runs
    through NET at (x, y), ...`): each word before ` at (x, y)` that is a net of the board."""
    import re
    out: dict[str, list[str]] = {}
    for line in lines:
        if not line.startswith("astar: open: "):
            continue
        head = line[len("astar: open: "):]
        net = next((n for n in sorted(names, key=len, reverse=True) if head.startswith(n + ": ") or head.startswith(n + " (ground): ")), None)
        if net is None:
            continue
        out[net] = [n for n in dict.fromkeys(re.findall(r"(\S+) at \(-?[\d.]+, -?[\d.]+\)", head)) if n in names and n != net]
    return out


def _asked(args: list[str]):
    """Whether astar's --nets and --except in ARGS leave a net to be routed (`*` any run of letters)."""
    import fnmatch
    only = [x for x in (_flag(args, "--nets") or "").split(",") if x]
    but = [x for x in (_flag(args, "--except") or "").split(",") if x]
    hit = lambda n, pats: any(fnmatch.fnmatchcase(n, x) for x in pats)
    return lambda n: (not only or hit(n, only)) and not hit(n, but)


def poured(board: Path) -> set[str]:
    """The nets with a pour drawn on the board, any layer, any size."""
    from . import kicad
    b = kicad.load(board)
    return {b.nets.get(q.net, "") for q in b.pours} - {""}


def unpoured(board: Path, args: list[str]) -> list[str]:
    """The nets that must have a pour and have none: the circuit file's power line as written and the
    board's ground nets, of three pads or more, that astar is asked to route and that --tracks and --drops
    do not name."""
    from . import cli, house, kicad
    try:
        b = kicad.load(board)
    except (Exception, SystemExit):
        return []                                      # not a board: astar says so, exit 2
    pads: dict[str, int] = {}
    for c in b.components:
        for p in c.pads:
            n = b.nets.get(p.net, "")
            pads[n] = pads.get(n, 0) + 1
    said = {x for f in ("--tracks", "--drops") for x in (_flag(args, f) or "").split(",") if x}
    have, asked = {b.nets.get(q.net, "") for q in b.pours}, _asked(args)
    want = list(dict.fromkeys([n for n in cli._circuit_power(board)] + sorted(n for n in pads if n and house.GROUND.match(n))))
    return [n for n in want if pads.get(n, 0) >= 3 and n not in have and n not in said and asked(n)]


def cap_vias(board: Path, rails: set[str], among: frozenset | None = None) -> tuple[int, list[str], set[str]]:
    """A via at each bypass cap's rail pad, on a rail with a pour, by pcb via's REF.PIN at the spot
    power._beside_cap ranks: beside the cap, the pin last. A cap whose copper (its near run) already
    reaches a via of the rail gets none. `among` (REF.PIN ...): only the caps whose rail pad, or the pin
    it serves, is one of those. (vias laid, the lines to print, the chip pins those caps serve)."""
    import contextlib
    import io
    from . import cli, kicad
    rules, fns, _said = cli._bypass_rules(board)
    b = kicad.load(board)
    todo: dict[str, tuple[float, float]] = {}
    pins: set[str] = set()
    for ch in sorted({ref for r in rules if r.verb == "bypass" for ref, _ in r.refs[1:]}):
        chip = b.component(ch)
        if chip is None:
            continue
        serve, _ = cli._bypass_pins(ch, rules, fns)
        for cap, pins in sorted(serve.items()):
            cp_ = b.component(cap)
            for pin in sorted(pins):
                up = next((q for q in chip.pads if q.number == pin), None)
                if cp_ is None or up is None or b.nets.get(up.net) not in rails:
                    continue
                cq = next((q for q in cp_.pads if q.net == up.net and q.side != "Both"), None)
                if cq is not None and (among is None or f"{cap}.{cq.number}" in among or f"{ch}.{pin}" in among):
                    todo.setdefault(f"{cap}.{cq.number}", (up.x, up.y))
                    pins.add(f"{ch}.{pin}")
    # the stub at the rail's class width, never under Board Setup's minimum track (the dock's 6 mil Default)
    classes, floor = kicad.NetClasses(board), kicad.min_track_width(board) or 0.0
    net_of = {f"{c.ref}.{q.number}": b.nets.get(q.net, "") for c in b.components for q in c.pads}
    laid, lines = 0, []
    for pad, pt in todo.items():
        buf = io.StringIO()
        ns = argparse.Namespace(file=board, nets=[pad], via=None, drill=None, width=max(classes.width(net_of[pad]), floor),
                                reach=1.0, near=1.5, strict=False,
                                clearance=None, o=None, prefer={pad: pt}, quiet=True)
        with contextlib.redirect_stdout(buf):
            cli._via(ns)
        said = buf.getvalue()
        laid += sum(int(l.split()[2]) for l in said.splitlines() if l.strip().endswith("via(s) written"))
        lines += [l.strip() for l in said.splitlines() if "at the pin" in l or l.startswith("REFUSED")]
    return laid, lines, pins


def plane_vias(board: Path, nets: list[str], leave: set[str], log: Path, among: frozenset | None = None) -> tuple[int, int, int, list[str]]:
    """pcb via on the board for the nets with a pour, after the near runs and the caps' vias: a via to its
    pour beside every surface pad that no copper serves yet, each tied to its pad by a stub (ground's too,
    on any stackup: astar joins no pad to a via that no copper ties to it). A pad in `leave` (a pin its near run joins to
    its bypass cap) whose copper reaches a via takes none. `among` (REF.PIN ...): only those pads are
    tried. Its whole say goes to LOG.
    (vias laid, stubs laid, pads left to the router, the pads whose via stands clear of a fine-pitch pin's
    way out, each `REF.PIN (the pin)`)."""
    import contextlib
    import io
    from . import cli
    buf = io.StringIO()
    ns = argparse.Namespace(file=board, nets=nets, via=None, drill=None, width=None, reach=1.0, near=1.5, strict=False,
                            clearance=None, o=None, quiet=True, leave=leave, among=among)
    with contextlib.redirect_stdout(buf):
        cli._via(ns)
    log.write_text(buf.getvalue())
    said = buf.getvalue().splitlines()
    done = next((l.split() for l in said if l.strip().endswith("via(s) written")), None)
    left = next((int(l.split()[1]) for l in said if l.startswith("via: ") and "left without a via" in l), 0)
    import re
    mark = "laid clear of a fine-pitch pin's way out: "
    clear = [m for l in said if mark in l for m in re.findall(r"\S+ \(\S+\)", l.split(mark, 1)[1].split(";")[0])]
    return (int(done[2]), int(done[0]), left, clear) if done else (0, 0, left, clear)




def wanted(board: Path, args: list[str] | tuple = (), pads: frozenset | None = None) -> tuple[list[dict], dict[str, int]]:
    """The pairs of pads the circuit file asks to stand joined by copper of their own, paired as the near
    pass pairs them (cli._wire_near): each pad of a near line to its nearest partner of its net already
    down on the line, pad edge to pad edge, and each bypass cap's rail pad with the pin it serves.
    (the pairs, the links that are no pair of this run by reason, a count each). A pair is a dict: pad,
    mate, net, kind ("bypass" or "near"), cross (a pad on each side of the board, or a through-hole pad),
    why. The reasons: ground (the pour's and the vias'), a net with a pour (placement only, but for its
    bypass pairs), twin pins of one part, a differential pair's net left whole for astar's pair (but under
    --skip pairs), a tapped pin (the tap line has it), a net or pad this run was not asked for."""
    import contextlib
    import io
    from . import cli, kicad, taps as _taps, tuck
    if not cli.circuit_file(board):
        return [], {}
    b = kicad.load(board)
    at = {f"{c.ref}.{q.number}": q for c in b.components for q in c.pads}
    asked, pours = _asked(list(args)), poured(board)
    whole = set() if "pairs" in (_flag(list(args), "--skip") or "") else set(pair_nets(board))
    tapped = {t.pin for t in _taps.read(board)[0]}
    bypass = [tuple(p) for p in cli._bypass_pairs(board, b)]
    serves = {frozenset(p) for p in bypass}
    with contextlib.redirect_stdout(io.StringIO()):
        lines = cli.near_lines(board)
    cand = list(bypass)
    for line in lines:
        by_net: dict = {}
        for n in line:
            if n in at:
                by_net.setdefault(at[n].net, []).append((n, at[n]))
        for same in by_net.values():
            for i, (n1, p1) in enumerate(same[1:], 1):
                mates = [(m, q) for m, q in same[:i] if m.split(".")[0] != n1.split(".")[0]] or same[:i]
                cand.append((n1, tuck.nearest_down(p1, mates)[1]))
    out, seen, apart = [], set(), {}
    for x, z in cand:
        p, q = at.get(x), at.get(z)
        if p is None or q is None or p.net != q.net or frozenset((x, z)) in seen:
            continue
        seen.add(frozenset((x, z)))
        net = b.nets.get(p.net, "")
        why = ("on no net" if not net
               else "this run was not asked for the net or the pad" if not asked(net) or (pads is not None and not {x, z} & pads)
               else "ground: the pour's and the vias'" if tuck.is_ground(net)
               else "twin pins of one part" if x.split(".")[0] == z.split(".")[0]
               else "a pair's net, left whole for astar's pair" if net in whole
               else "a tapped pin: its tap run is laid by pcb" if {x, z} & tapped
               else "a net with a pour: placement only" if net in pours and frozenset((x, z)) not in serves
               else None)
        if why:
            apart[why] = apart.get(why, 0) + 1
            continue
        out.append({"pad": x, "mate": z, "net": net, "kind": "bypass" if frozenset((x, z)) in serves else "near",
                    "cross": p.side != q.side or p.side == "Both", "why": ""})
    return out, apart


def run(a, keep, work, drc, name: str = "astar", pads: frozenset | None = None, near_first: bool = True, steps: bool = True) -> int:
    """The verb. `name` names its files in build/pcb (NAME.<name>-plan.json, .log, -findings.json):
    pcb reroute runs this under its own name, so the whole board's findings stay beside it. `pads`
    (REF.PIN ...) keeps the steps before the route to those pads: an exposed pad among them, a near run
    with an end among them, a bypass cap's via and a plane via at one of them; and the widths' look
    lines to the nets asked for. What the last lines can name goes on `a.found` (the open nets, the nets
    astar names in their way, the near runs, the exposed pads) for the next: line. `near_first` False:
    no near run is laid before the route, and every pair is the router's (pcb reroute's second route,
    when a run laid first shut a pin of another net in); `a.near_laid` is how many were laid. `steps`
    False: none of the steps before the route runs (pcb reroute --ties: the copper at a few pads is
    astar's to lay again, and nothing is put down for it first).
    The circuit file's tap lines go to astar as they are (--taps PIN=PAD): a tapped pin gets no tie,
    and where its run stands no via and nothing else of its net."""
    board: Path = a.file
    if board.suffix.lower() != ".kicad_pcb":
        raise SystemExit("astar routes a KiCad board (NAME.kicad_pcb)")
    if not board.is_file():
        raise SystemExit(f"astar: no such board: {board}")
    exe = binary()
    if not exe:
        raise SystemExit("astar is not installed: clone github.com/shieldyguy/astar-router and run its ./install.sh "
                         "(it puts astar in ~/.local/bin); or name a binary in $ASTAR")
    for flag in ("-o", "--out", "--plan", "--scene"):
        if flag in a.args:
            raise SystemExit(f"astar: {flag} is this verb's to give: the routed board is BOARD itself, the plan build/pcb/NAME.astar-plan.json")
    bare = unpoured(board, a.args)
    if bare:
        print(f"astar: no pour on {board.name} for {', '.join(bare)}: pcb pour {board} --add {bare[0]} LAYER [--rect X,Y,W,H] draws one "
              f"(no --rect: a plane; with it a region, several nets on a layer), then pcb astar {board} again; "
              f"--tracks {','.join(bare)} routes {'it as a track' if len(bare) == 1 else 'them as tracks'}. Nothing is routed", file=sys.stderr)
        return 2
    lay_first = "--lay-first" in a.args              # the verb's own flag: the order before 12/20
    do_moves = "--moves" in a.args                   # the verb's own flag: the bypass capacitors' lines after the route (astar_moves)
    a.args = [x for x in a.args if x not in ("--lay-first", "--moves")]
    w = work(board)
    w.mkdir(parents=True, exist_ok=True)
    routed, plan, log = w / f"{board.stem}.{name}-routed.kicad_pcb", w / f"{board.stem}.{name}-plan.json", w / f"{board.stem}.{name}.log"
    kept = keep(board, "astar")
    usage = subprocess.run([exe], capture_output=True, text=True).stderr
    # exposed pads first, the house way: pcb thermal lays their open vias and cuts their paste clear of them.
    # astar then finds each pad already down to its plane and puts no via of its own in it. A pad no via
    # fits in is named, here and at the end, and the route goes on
    bare_pads = thermal(board, w / f"{board.stem}.{name}-thermal.log", pads=pads) if steps else []
    a.args = taps_flag(board, a.args, usage)
    # then the near runs, after the exposed pads as in the chains (a run ends on its net's nearest copper, a
    # thermal via among it) and before any plane via, which would stand in the run's way. Every run that
    # lies is laid; one that does not is the router's, measured on the routed board and named at the end
    said_near: list[str] = []
    say_near = lambda line: (said_near.append(line), print(line))
    # the near pairs go to astar (--near), the bypass pairs as --bypass, and it lays every via to a pour: copper
    # laid before the route is fixed to it and shut pins in. pcb lays first what astar does not hold: the taps
    # (given --taps alone astar kept none of the interface's nine), and for an astar that takes no --bypass
    # each bypass cap's track to its pin
    pairs: list[dict] = []                     # every near pair of this run
    laid_first: list[dict] = []                # the bypass pairs the pass before the route laid
    ask: list[dict] = []                       # the pairs left to astar (--near, and --bypass for a bypass pair)
    new_order = False
    if steps and near_first:
        old = ("--lay-first" if lay_first else "the caller gave --near, and its pairs are astar's" if _flag(a.args, "--near") is not None
               else "this astar takes no --near" if "--near" not in usage else None)
        if old:
            print(f"astar: order: the near runs, the cap vias and the plane vias are laid by pcb before the route ({old})")
        else:
            new_order = True
    cap_first = True                           # pcb lays the via at each bypass cap (False: astar's --bypass puts it there)
    if new_order:
        from . import cli as _cli, kicad as _kicad
        pairs, apart = wanted(board, a.args, pads)
        # the pass says nothing here: what it laid is read on the board and from its own account of the taps
        tapped: dict = {}
        # an astar that takes --bypass lays each bypass pair's track itself, by its own rules; it lays nothing for
        # a pair the board joins already, so pcb lays none of them first. An astar without it: pcb lays them
        astar_lays = "--bypass" in usage
        _left, fenced = near(board, a.args, w / f"{board.stem}.{name}-near.log", say=said_near.append, pads=pads,
                             bypass_only=not astar_lays, taps_only=astar_lays, taps=tapped)
        by = [e for e in pairs if e["kind"] == "bypass"]
        laid_first = [e for e, m in zip(by, measured(board, by)) if m["copper_mm"] is not None and not m["vias"]]
        ask = [e for e in pairs if e not in laid_first]
        # the taps the pass could not lay are astar's (--taps), named with the pass's reason and measured after the route
        _b = _kicad.load(board)
        pad_net = {f"{c.ref}.{q.number}": _b.nets.get(q.net, "") for c in _b.components for q in c.pads}
        mate = {t.pin: t.pad for t in (taps_read(board) if _cli.circuit_file(board) else [])}
        handed = [{"pad": pin, "mate": mate.get(pin, ""), "net": pad_net.get(pin, ""), "why": why} for pin, why in tapped.get("left", {}).items()]
        n_taps = len(tapped.get("laid", [])) + len(handed)
        # every bypass pair of the nets asked for is stated, a cap on a tapped pin too (astar takes it): capacitor
        # first, a caller's own pairs with these and a pair named by both once; every other pair goes as --near
        a.args, stated = pair_flags(board, a.args, usage, pairs, pads, _b)
        if "--bypass" in usage:
            cap_first = False
        else:
            print("astar: order: the via at each bypass cap is laid by pcb before the route (this astar takes no --bypass)")
        print(f"astar: near: {len(pairs)} pair(s) of the circuit file: {len(laid_first)} bypass pair(s) laid by pcb before the route, "
              f"{len(ask)} given to astar, {sum(1 for e in ask if e['cross'])} of those with a pad on each side of the board or a through-hole pad"
              + (f"; {len(stated)} bypass pair(s) stated to astar (--bypass): the rail's via at the capacitor"
                 + (f", {sum(1 for x in stated if x.split('=')[-1] in mate)} of them a cap on a tapped pin" if any(x.split("=")[-1] in mate for x in stated) else "")
                 if not cap_first and stated else "")
              + (f"; {sum(apart.values())} link(s) of the near lines are no pair of this run: " + ", ".join(f"{n} {why}" for why, n in apart.items()) if apart else ""))
        if n_taps:
            print(f"astar: near: {n_taps - len(handed)} of {n_taps} tap run(s) laid by pcb"
                  + ("; not laid, astar's: " + "; ".join(f"{e['pad']} -> {e['mate']} ({e['why']})" for e in handed) if handed else ""))
    elif not steps:
        handed, fenced = [], []
    elif near_first:
        handed, fenced = near(board, a.args, w / f"{board.stem}.{name}-near.log", say=say_near, pads=pads)
    else:
        handed, fenced = [], []
        print("astar: near: no near run laid before this route: every pair is the router's")
    import re as _re
    a.near_laid = sum(int(m.group(1)) for line in said_near if (m := _re.search(r"(\d+) near and tap run\(s\) laid", line)))
    # then a via at each bypass cap on a rail with a pour, so power reaches the cap first and then its pin
    # (the author 12/15): astar drops a plane via from wherever along the near run is cheapest, the pin's end
    # included, and puts none where the copper already reaches one
    from .tuck import is_ground
    asked = _asked(a.args)
    nets = sorted(n for n in poured(board) if asked(n))
    rails = {n for n in nets if not is_ground(n)}
    pins: set[str] = set()
    if rails and ((steps and not new_order) or (new_order and cap_first)):
        capped, said, pins = cap_vias(board, rails, pads)
        print(f"astar: {capped} via(s) at the bypass caps of {' '.join(sorted(rails))}, beside each cap before its pin")
        for line in said:
            print("astar: cap via: " + line)
    # then the plane vias, pcb via's: a via to its pour beside every surface pad of each poured net that no
    # copper serves yet, tied to the pad by a stub. A bypass pin its near run joins to its cap is served by the cap's via and takes none
    if nets and steps and not new_order:
        vlog = w / f"{board.stem}.{name}-via.log"
        laid, stubs, left, clear = plane_vias(board, nets, pins, vlog, pads)
        print(f"astar: {laid} via(s) to the pours of {' '.join(nets)}, {stubs} by a stub"
              + (f"; {left} pad(s) with no room for one are the router's ({vlog.name})" if left else ""))
        if clear:
            # a spot in the mouth of another net's fine-pitch pin shuts that pin in (the g474's J1.A6: 41 of 42 nets)
            print(f"astar: via: {len(clear)} laid clear of a fine-pitch pin's way out, not at the spot nearest its pad: {', '.join(clear)}")
    # (astar writes its output with the project files copied beside it: a scratch name in build/pcb, then the board alone taken)
    r = subprocess.run([exe, "route", str(board), "-o", str(routed), "--plan", str(plan), *a.args], capture_output=True, text=True)
    log.write_text(r.stderr + r.stdout)
    for line in (r.stderr + r.stdout).splitlines():
        if not line.startswith("astar: REFILL"):      # the refill is done below
            print(line)
    if r.returncode in (2, 4) or not routed.is_file():
        shutil.copyfile(kept, board)
        print(f"astar: {board.name} is left as it was (astar exit {r.returncode}); its log: {log}", file=sys.stderr)
        return r.returncode or 2
    shutil.copyfile(routed, board)
    for sib in routed.parent.glob(f"{routed.stem}.kicad_*"):
        sib.unlink()                                   # the scratch board and the project files copied beside it
    if do_moves:
        from . import astar_moves
        astar_moves.report(board, plan, a.args)
    if fenced:
        # a tap's fence kept the route off its pin and run; its work done, it comes off (its pour keepout stays)
        import contextlib
        import io
        from . import cli
        from . import kicad
        with contextlib.redirect_stdout(io.StringIO()):
            cli._keep(board, "keepout")
            kicad.keepouts_strip(board, board, [f"tap {pin}" for pin in fenced])
        print(f"astar: the tap fences are off again: {' '.join(fenced)}")
    print(f"{board.name}: routed by astar (exit {r.returncode}); plan {plan}")
    # a classed net laid under its class width, said where the route ends: astar's own line calls a thin run
    # "a stub at a pad", and on the review's board (12/18) half of an 18 mm VBUS run was 7.5 to 10 mil against
    # a 20 mil class, seen only by `pcb widths`. No gate holds a class net to its width; this says it
    from . import netcheck
    for line in netcheck.thin_lines(board, nets=None if pads is None else asked):
        print("astar: " + line)
    # (the open nets' own next: line is this verb's last, not the DRC's: said once)
    judged = argparse.Namespace(file=board, silk=False, project=None, parity=False, no_refill=False, all=False, o=None, ground_stub=1.5, hint=False)
    rc = drc(judged)
    # what the steps before the route could not do, read on the routed board and said last: nothing refused, nothing hidden
    # every pair of this run is read on the routed board, whoever laid it; one that is not a short track is
    # a finding, said once (a pair with a pad on each side or a through-hole pad has a via by its nature)
    first = {id(e) for e in laid_first}
    pair_runs = [dict(e, by="pcb" if id(q) in first else "astar") for q, e in zip(pairs, measured(board, pairs)) if e["long"] or (e["vias"] and not e["cross"])]
    runs = measured(board, handed) + pair_runs
    found = w / f"{board.stem}.{name}-findings.json"
    code = r.returncode or (6 if runs or bare_pads else rc)
    import json
    from . import kicad
    # (a net --drops names is joined off this board: open here by its flag, and no finding)
    opens = [n for n in getattr(judged, "open_nets", []) if n not in (_flag(a.args, "--drops") or "").split(",")]
    way = in_way((r.stderr + r.stdout).splitlines(), set(kicad.load(board).nets.values()))
    a.found = {"open": opens, "way": list(dict.fromkeys(n for o in opens for n in way.get(o, []) if n not in opens)), "near": runs, "thermal": bare_pads,
               "open_pads": getattr(judged, "open_pads", []), "flags": flags(a.args)}
    found.write_text(json.dumps({"board": str(board), "exit": code, "astar_exit": r.returncode, "flags": flags(a.args), "open": opens,
                                 "near": runs, "thermal": bare_pads}, indent=1) + "\n")
    for e in runs:
        if e.get("by"):
            print(f"astar: near: {e['pad']} -> {e['mate']} ({e['net']}) " + ("laid by pcb before the route" if e["by"] == "pcb" else "given to astar")
                  + f", not a short track: {e['routed']}")
        else:
            print(f"astar: near: {e['pad']} -> {e['mate']} ({e['net']}) routed by astar, not as a near run: {e['routed']}; in the near run's way: {e['why']}")
    for e in bare_pads:
        print(f"astar: thermal: {e['pad']}{' (' + e['net'] + ')' if e['net'] else ''} has no via: {e['why']}")
    long = sum(1 for e in runs if e["long"])
    tail = f"{len(bare_pads)} exposed pad(s) without a via; {found}"
    if new_order and (runs or bare_pads):
        print(f"{board.name}: routed with findings (exit {code}): of {len(pairs)} near pair(s) ({len(laid_first)} laid by pcb, {len(ask)} given to astar) "
              f"{len(pair_runs)} not a short track, and {len(runs) - len(pair_runs)} tap run(s) left to astar; {long} routed long "
              f"(over {NEAR_STRETCH:g}x the gap + {NEAR_SLACK:g} mm, or by no track); {tail}")
    elif runs or bare_pads:
        print(f"{board.name}: routed with findings (exit {code}): {len(runs)} near run(s) left to astar, {long} routed long "
              f"(over {NEAR_STRETCH:g}x the gap + {NEAR_SLACK:g} mm, or by no track); {tail}")
    elif pairs:
        print(f"{board.name}: {len(pairs)} near pair(s) each a short track ({len(laid_first)} laid by pcb, {len(ask)} by astar), every exposed pad with its vias (exit {code}); {found}")
    else:
        print(f"{board.name}: every near run laid as a near run, every exposed pad with its vias (exit {code}); {found}")
    return code
