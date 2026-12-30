# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb nets BOARD: which nets the copper already carries right.

After a sheet changes under a routed board (the client imports: symbols
swapped, footprints swapped in place, nets renamed), most routing
still holds and some does not. KiCad's DRC names the nets on every
finding; this reads it per net, zones refilled in memory, the board left
as it is:

    complete    copper joins every pad, touches no other net, ends on something
    incomplete  copper on it, but pads still apart (the unrouted count says how many)
    shorted     its copper touches another net's (the other net named)
    dangling    joined, but a track or via ends in the air
    unrouted    two or more pads and no copper at all
    single      one pad: nothing to route

Islands come from KiCad's own geometry (the pinned KiCad 11 over its API,
pours refilled), not the net names the copper wears, so a renamed net still
reads complete.
The crossings list each track or via landing on pads of two nets: after
footprints swap in place or a header is re-pinned, that is where a short
starts. --renet gives an island whose pads all agree their net (keeps
build/pcb/NAME.before-renet.kicad_pcb). Clearance is DRC's question."""
from __future__ import annotations

import json
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from lcsc2kicad import sx

from .kicad import _net_table, cli, kicad_env
from . import units as U

_NET = re.compile(r"\[([^\]]*)\]")


def _board_nets(board: Path) -> tuple[dict, dict]:
    """net -> pad count, net -> copper item count (tracks, arcs, vias, zones)."""
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    table = _net_table(doc)

    def name_of(nn) -> str:
        if nn is None or len(nn) < 2:
            return ""
        if len(nn) > 2:
            return str(nn[2])
        v = nn[1]
        return str(v) if isinstance(v, sx.Str) or not str(v).lstrip("-").isdigit() else table.get(int(v), "")

    pads, copper = Counter(), Counter()
    for n in doc:
        if not (isinstance(n, list) and n):
            continue
        if n[0] == "footprint":
            for p in n:
                if isinstance(p, list) and p and p[0] == "pad":
                    nm = name_of(sx.get(p, "net"))
                    if nm:
                        pads[nm] += 1
        elif n[0] in ("segment", "arc", "via", "zone"):
            nm = name_of(sx.get(n, "net"))
            if nm:
                copper[nm] += 1
    return pads, copper


def check(board: Path, renet: bool = False) -> dict:
    """Per pad net, from copper islands built by contact in KiCad's own
    geometry (pads, tracks, vias, pours refilled), whatever net name the
    copper wears. renet: an island whose pads agree takes their net."""
    from .kicad import kipy_run
    board = board.resolve()
    with tempfile.TemporaryDirectory(prefix="pcb-nets-") as tmp:
        rep = Path(tmp) / "islands.json"
        r = kipy_run("islands.py", board, rep, *(["--renet"] if renet else []), writes=board if renet else None, timeout=1800)
        if not rep.exists():
            raise SystemExit("islands failed: " + "\n".join((r.stderr or r.stdout).strip().splitlines()[-5:]))
        d = json.loads(rep.read_text())
    out = {}
    for nm, pins in d["pads"].items():
        isl = [i for i in d["islands"] if set(i["pads"]) & set(pins)]
        reached = {p for i in isl for p in i["pads"] if p in pins}
        others = sorted({n for i in isl for n in i["pad_nets"] if n != nm})
        wrong_name = sorted({w for i in isl for w in i["worn"] if w != nm})
        groups = len(isl) + len(set(pins) - reached)
        if len(pins) <= 1 and not isl:
            verdict = "single"
        elif others:
            verdict = "shorted"
        elif not isl:
            verdict = "unrouted"
        elif groups > 1:
            verdict = "incomplete"
        else:
            verdict = "complete"
        out[nm] = {"verdict": verdict, "pads": len(pins), "unrouted": max(groups - 1, 0), "shorted_to": others,
                   "worn": wrong_name, "pins_apart": sorted(set(pins) - reached)}
    out["__bridges__"] = d.get("bridges", [])
    floating = [i for i in d["islands"] if not i["pad_nets"]]
    out["__floating__"] = {"islands": len(floating), "tracks": sum(i["tracks"] for i in floating)}
    return out


_DRC_NET = re.compile(r"\[([^\[\];]+)\] (?:on|of) ")


def overrule(res: dict, viol) -> dict:
    """The islands' verdicts held to KiCad's DRC on the filled board: a net
    the islands call complete that DRC still finds unconnected is
    incomplete, its DRC findings kept as `drc_open` (SHT40 breakout:
    "4 complete" and "every step clean" over U1.4 GND open
    under a pour keepout, DRC's unconnected_items 1). A finding naming no
    net of the board goes in __drc_open__."""
    stray = []
    for sev, typ, txt in viol:
        if typ != "unconnected_items":
            continue
        m = _DRC_NET.search(txt)
        n = m.group(1) if m else None
        r = res.get(n) if n and not n.startswith("__") else None
        if r is None:
            stray.append(txt)
            continue
        r.setdefault("drc_open", []).append(txt)
        if r["verdict"] in ("complete", "single"):
            r["verdict"] = "incomplete"
        r["unrouted"] = max(r.get("unrouted", 0), len(r["drc_open"]))
    if stray:
        res["__drc_open__"] = stray
    return res


def lines(res: dict) -> list[str]:
    by = defaultdict(list)
    fl = res.get("__floating__", {})
    for nm, r in res.items():
        if not nm.startswith("__"):
            by[r["verdict"]].append(nm)
    order = ("complete", "incomplete", "shorted", "unrouted", "single")
    renamed = sum(1 for nm, r in res.items() if not nm.startswith("__") and r["worn"] and r["verdict"] == "complete")
    out = [", ".join(f"{len(by[k])} {k}" for k in order if by[k])
           + (f"; {fl['islands']} island(s) of copper reaching no pad ({fl['tracks']} tracks)" if fl.get("islands") else "")
           + (f"; {renamed} complete net(s) whose copper still wears an old name (--renet)" if renamed else "")]
    br = res.get("__bridges__", [])
    if br:
        out.append(f"  {len(br)} crossing(s), copper on pads of two nets (the shorts start here):")
        for b in br:
            out.append(f"    {b['kind']} wearing {b['worn'] or 'no net'} {tuple(b['from'])}->{tuple(b['to'])} mm on {', '.join(b['pads'])}")
    for k in order[1:4]:
        for nm in sorted(by[k]):
            r = res[nm]
            extra = {"incomplete": f"{r['unrouted']} gap(s); apart: {' '.join(r['pins_apart'][:6]) or 'islands'}"
                     + (f"; KiCad's DRC: {r['drc_open'][0]}" if r.get("drc_open") else ""),
                     "shorted": "to " + ", ".join(r["shorted_to"]),
                     "unrouted": f"{r['pads']} pads, no copper"}[k]
            out.append(f"  {k:10s} {nm:24s} {extra}")
    for txt in res.get("__drc_open__", []):
        out.append(f"  unrouted   (KiCad's DRC) {txt}")
    return out


def verdicts(board: Path) -> dict:
    """check(board), kept beside it as NAME.nets.json and read back while
    the board is older than it: one step's after is the next one's before."""
    board = Path(board)
    cache = board.with_suffix(".nets.json")
    if cache.exists() and cache.stat().st_mtime >= board.stat().st_mtime:
        try:
            return json.loads(cache.read_text())
        except ValueError:
            pass
    res = check(board)
    cache.write_text(json.dumps(res, indent=1))
    return res


def judge(after: dict, before: dict | None = None, final: bool = False, block: bool = False) -> tuple[list[str], list[str]]:
    """(what fails a route step, the nets the step broke). Fails: a short
    anywhere; on the final board, any net not complete. Broke: a net complete
    before the step and not after (thermo route-1: tuck's LED run, torn up
    and not laid back); open at the end, it fails then.
    `block`: a block laid out alone, its ground the drops' and the host's
    pour (pcb ground --drops checked every pad has one): a ground net open
    on the final board is no failure."""
    nets = {k: v for k, v in after.items() if not k.startswith("__")}
    fails, ripped, seen = [], [], set()
    for n, r in sorted(nets.items()):
        if r["verdict"] == "shorted":
            for o in r["shorted_to"]:
                pair = tuple(sorted((n, o)))
                if pair not in seen:
                    seen.add(pair)
                    fails.append(f"short {pair[0]} to {pair[1]}")
    bad = lambda n: n in nets and nets[n]["verdict"] not in ("complete", "single", "shorted")
    for n in sorted(nets):
        if final and bad(n) and not (block and re.match(r"^(?:[ADP]?GND[A-Z0-9_]*|GND|VSS[A-Z0-9_]*|0V)$", n, re.I)):
            fails.append(f"open {n} ({nets[n]['verdict']}: {nets[n]['unrouted']} gap(s))")
        elif before and before.get(n, {}).get("verdict") == "complete" and bad(n):
            ripped.append(n)
    return fails, ripped


CORRIDOR = 1.5      # mm either side of the open gap's straight line: a part with a pad in it is in the way
EXIT = 2.0          # mm out from a pad's outer edge, the way a track leaves it
TRACK = 0.2         # mm, the house track: a body this near the exit strip is on it


def _at_exit(b, c, p) -> list[str]:
    """The other parts whose body (pads and outline; the courtyard's
    stand-in) sits within a track width of the pad's exit: the strip EXIT
    mm long running out from the pad, away from its own part's centre on
    the nearer axis, as wide as the pad."""
    dx, dy = p.x - c.x, p.y - c.y
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return []                                          # a centre pad has no side to leave by
    hw, hh = p.style.width / 2, p.style.height / 2
    if abs(p.angle) % 3.14159 > 0.785 and abs(p.angle) % 3.14159 < 2.356:
        hw, hh = hh, hw                                    # a pad turned a quarter: its size swaps axes
    if abs(dx) >= abs(dy):
        sx = 1 if dx > 0 else -1
        x0, x1 = sorted((p.x + sx * hw, p.x + sx * (hw + EXIT)))
        y0, y1 = p.y - hh, p.y + hh
    else:
        sy = 1 if dy > 0 else -1
        y0, y1 = sorted((p.y + sy * hh, p.y + sy * (hh + EXIT)))
        x0, x1 = p.x - hw, p.x + hw
    x0, y0, x1, y1 = x0 - TRACK, y0 - TRACK, x1 + TRACK, y1 + TRACK
    out = []
    for o in b.components:
        if o is c or o.mounting:
            continue
        a0, b0, a1, b1 = o.bbox()
        if a0 <= x1 and a1 >= x0 and b0 <= y1 and b1 >= y0:
            out.append(o.ref)
    return sorted(out)


def _seg_dist(p, a, b) -> float:
    import math
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _held(board: Path) -> set[str]:
    """The parts a placement finding never moves: the connectors seed listed, and every locked part."""
    from .cli import _work
    bf = _work(board) / "blocks.json"
    try:
        return set(json.loads(bf.read_text()).get("connectors", [])) if bf.exists() else set()
    except ValueError:
        return set()


def placement(board: Path, res: dict, opens: list[str], detours: list[dict] = (),
              moves_on: Path | None = None) -> list[str]:
    """The placement finding for nets the route left open and runs the
    cleanup could not shorten: the parts in the way, as `pcb where` lines
    the builder runs, then `pcb put` with the line where prints. A person:
hard routing is a placement problem; on thermo 23 route orders
    were tried round the USB-C corner, and the fix that worked was three
    parts moved. A part is in the way when a pad of it lies within
    CORRIDOR mm of the straight line across the gap, or beside a detour's run; connectors and locked parts
    stay, the open net's own free part goes to its pin."""
    import math
    from . import kicad
    b = kicad.load(board)
    on = moves_on or board                                  # the placement the lines move parts on
    held = _held(on) | {c.ref for c in b.components if c.locked or c.mounting}
    name = lambda n: b.nets.get(n, "") if n is not None else ""
    pads = [(c, p) for c in b.components for p in c.pads]
    out = []
    for net in opens:
        mine = [(c, p) for c, p in pads if name(p.net) == net]
        apart = set((res.get(net) or {}).get("pins_apart") or [])
        key = lambda q: f"{q[0].ref}.{q[1].number}"
        A = [q for q in mine if key(q) in apart]
        B = [q for q in mine if key(q) not in apart]
        d = lambda e: math.dist((e[0][1].x, e[0][1].y), (e[1][1].x, e[1][1].y))
        if A and B:
            # pads apart from the net's copper: the nearest pair across the gap
            (ca, pa), (cb, pb) = min(((x, y) for x in A for y in B), key=d)
        else:
            # no copper on the net at all, every pad apart: the two farthest apart, never one pad twice
            # (sensor-mcu and thermo: "U1.25 to U1.25 (0.0 mm)")
            two = [(x, y) for i, x in enumerate(mine) for y in mine[i + 1:] if key(x) != key(y)]
            if not two:
                continue
            (ca, pa), (cb, pb) = max(two, key=d)
        gap = math.dist((pa.x, pa.y), (pb.x, pb.y))
        way: dict[str, set[str]] = {}
        for c, p in pads:
            nn = name(p.net)
            if c.ref in (ca.ref, cb.ref) or nn == net or c.ref in held or not nn:
                continue
            if _seg_dist((p.x, p.y), (pa.x, pa.y), (pb.x, pb.y)) <= CORRIDOR + max(p.style.width, p.style.height) / 2:
                way.setdefault(c.ref, set()).add(nn)
        first = sorted(way)
        # what sits on each open pad's way out: an SWD header turned against U1's row and R2/D1
        # tucked in front of pins 23 and 25 showed only in the picture (sensor-mcu, thermo)
        exits = {f"{c.ref}.{p.number}": _at_exit(b, c, p) for c, p in ((ca, pa), (cb, pb))}
        # the open net's own small part goes to its pin; a chip or a connector is not moved for one net
        own = min((c for c in (cb, ca) if c.ref not in held and len(c.pads) <= 8), key=lambda c: len(c.pads), default=None)
        to = pa if own is cb else pb
        to_ref = ca if own is cb else cb
        out.append(f"placement: {net} is open, {ca.ref}.{pa.number} to {cb.ref}.{pb.number} ({gap:.1f} mm)"
                   + "".join(f"; at {k}'s exit: {', '.join(v)}" for k, v in exits.items() if v)
                   + (f"; in the way: " + ", ".join(f"{r} ({' '.join(sorted(way[r]))})" for r in first[:4]) if first else "")
                   + ". The fix is a part moved, not another route order:")
        first = list(dict.fromkeys([r for v in exits.values() for r in v if r not in held and r not in (ca.ref, cb.ref)] + first))
        # the parts named are the geometry's guess; the blocker can be copper laid earlier (the
        # SHT40's +3V3 easy run across U1.4's exit, where the line blamed C1)
        if own is not None:
            out.append(f"  pcb where {on} {own.ref} --near {to_ref.ref}.{to.number}     ({net}'s own part, to the pin it serves)")
        for r in first[:3]:
            out.append(f"  pcb where {on} {r}     (in the way)")
        out.append(f"  then pcb put {on} \"PUT LINE\" with the line where prints, and the route again on the moved placement")
        out.append(f"  the parts above are a guess from the geometry: pcb reroute {board} {net} first, whose `open:` lines name the copper in its way")
    for d in detours:
        pts = [tuple(map(float, q.split(","))) for q in d["key"].split("|")[2].split(";") if q]
        pts = [(x, -y) for x, y in pts]                         # the key is the file's frame; the board's is Y up
        x0, y0 = min(x for x, _ in pts) - 0.5, min(y for _, y in pts) - 0.5
        x1, y1 = max(x for x, _ in pts) + 0.5, max(y for _, y in pts) + 0.5
        near = sorted({c.ref for c, p in pads if x0 <= p.x <= x1 and y0 <= p.y <= y1 and name(p.net) != d["net"] and c.ref not in held})
        out.append(f"placement: {d['net']} runs a detour at ({d['at'][0]:g}, {d['at'][1]:g}) {d['layer']} that no shorter shape clears"
                   + (f"; beside it: {', '.join(near[:4])}" if near else "") + ". The fix is a part moved:")
        for r in near[:3]:
            out.append(f"  pcb where {on} {r}")
    return out


THIN_MIN = 1.0      # mm of track under its class width before it is a finding; a neck-down at a fine pad is shorter


def thin_runs(board: Path) -> list[dict]:
    """Each net in a class other than Default with track narrower than its
    class width, THIN_MIN mm of it or more: {net, cls, want, width, length,
    at, layer}, `at` the longest such segment's middle in the board frame.
    relay-2ch: a router necked a 3.0 mm CONTACT net (2 oz) to 0.2 mm for
    about 20 mm beside the relay pins and nothing said so."""
    import math
    from lcsc2kicad import sx
    from .kicad import NetClasses
    from .kicad import _doc
    doc = _doc(Path(board))
    table = _net_table_of(doc)
    cls = NetClasses(Path(board))
    got: dict[tuple, dict] = {}
    for s in doc:
        if not (isinstance(s, list) and s and s[0] in ("segment", "arc")):
            continue
        n = sx.get(s, "net")
        if n is None or len(n) < 2:
            continue
        v = str(n[1])
        net = table.get(int(v), "") if v.lstrip("-").isdigit() and len(n) == 2 else str(n[-1])
        if not net or cls.of(net) == "Default":
            continue
        want = cls.width(net)
        w = sx.floats(s, "width", 1)[0] if sx.get(s, "width") else 0.0
        if w >= want - 1e-3:
            continue
        (ax, ay), (bx, by) = sx.floats(s, "start"), sx.floats(s, "end")
        L = math.hypot(bx - ax, by - ay)
        lay = str(sx.get(s, "layer")[1]) if sx.get(s, "layer") else "?"
        e = got.setdefault((net, round(w, 3)), {"net": net, "cls": cls.of(net), "want": want, "width": round(w, 3),
                                                 "length": 0.0, "longest": 0.0, "at": (0.0, 0.0), "layer": lay})
        e["length"] += L
        if L > e["longest"]:
            e.update(longest=L, at=(round((ax + bx) / 2, 2), round(-(ay + by) / 2, 2)), layer=lay)
    return sorted((e for e in got.values() if e["length"] >= THIN_MIN), key=lambda e: (-e["length"], e["net"]))


def _net_table_of(doc) -> dict[int, str]:
    return {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}


def thin_lines(board: Path, nets=None) -> list[str]:
    """thin_runs as lines. `nets`: a test of a net's name; only the nets it passes are said."""
    return [f"look: {e['net']} runs {e['length']:.1f} mm at {U.mil(e['width'])}, under its class {e['cls']} {U.mil(e['want'])}; "
            f"the longest piece at ({e['at'][0]:g}, {e['at'][1]:g}) {e['layer']}"
            f". Lay it by hand at its width (pcb strip --net {e['net']}, then pcb wire) or as a pour (pcb pour), or room for it by a part moved"
            for e in thin_runs(board) if nets is None or nets(e["net"])]
