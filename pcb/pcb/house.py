# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""House measures on a routed board: which nets are ground or a
plane (`protected`, the nets the section verbs leave alone), differential pairs by name and class, and the grade `pcb drc`
prints after KiCad's DRC: the ground-trace measure, and what `pcb cleanup`
would still find. Ground is never routed as track
(~/tools/pcb/docs/routing.md); a run of ground track past a pad's stub is
counted here.
"""
from __future__ import annotations

import fnmatch
import math
import re
from pathlib import Path

GROUND = re.compile(r"^(?:[ADP]?GND[A-Z0-9_]*|GND|VSS[A-Z0-9_]*|0V)$", re.I)
STUB = 1.5                                            # mm: a ground run this short is a pad-to-via stub


def _doc(board: Path):
    from lcsc2kicad import sx
    return sx, sx.parse(board.read_text(encoding="utf-8"))[0]


def _read(board: Path):
    """_doc for a reader that changes nothing: kicad's one parse per file state, shared (cleanup's gate
    asks ground_runs and copper_layers of one board in turn, a parse each)."""
    from lcsc2kicad import sx
    from . import kicad
    return sx, kicad._doc(board)


def _net_names(sx, doc) -> tuple[dict[int, str], set[str]]:
    table = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    names = set(table.values())
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        for p in (q for q in fp if isinstance(q, list) and q and q[0] == "pad"):
            n = sx.get(p, "net")
            if n is not None and len(n) > 1 and not str(n[1]).lstrip("-").isdigit():
                names.add(str(n[-1]) if len(n) > 2 else str(n[1]))
    return table, {x for x in names if x}


def _net_of(node, sx, table) -> str:
    n = sx.get(node, "net")
    if n is None or len(n) < 2:
        return ""
    v = str(n[1])
    return table.get(int(v), "") if v.lstrip("-").isdigit() else v


# a pair's two halves differ only in this token, with anything (or an _-led tail) around it:
# USB_G4_DP/USB_G4_DM, USB_USB_DP_C/USB_USB_DM_C, D+/D-, LVDS_P/LVDS_N, CLK+/CLK-
PAIR = re.compile(r"^(?P<base>.*?)(?P<pol>D\+|D-|DPLUS|DMINUS|DP|DM|DN|_P|_N|\+|-)(?P<tail>_[A-Za-z0-9]+)?$", re.I)
_PAIR_POS = {"D+": "usb+", "DPLUS": "usb", "DP": "usb", "_P": "pn", "+": "pm"}
_PAIR_NEG = {"D-": "usb+", "DMINUS": "usb", "DM": "usb", "DN": "usb", "_N": "pn", "-": "pm"}


def diff_pairs(names, board: Path | None = None) -> list[tuple[str, str]]:
    """(positive, negative) for every differential pair among `names`: two
    nets differing only in DP/DM (or DN, D+/D-, _P/_N, +/-), the token
    last or before an _-led tail, and the two nets of a net class named
    for a pair (DIFF, PAIR, USB) in the board's .kicad_pro. A pair is laid
    as a pair (route_diff), and a fanout via in it is a stub the router must undo."""
    names = set(names)
    pos: dict[tuple, str] = {}
    neg: dict[tuple, str] = {}
    for n in names:
        m = PAIR.match(n)
        if not m:
            continue
        pol = m.group("pol").upper()
        key = (m.group("base").upper(), (m.group("tail") or "").upper())
        if pol in _PAIR_POS:
            pos[key + (_PAIR_POS[pol],)] = n
        elif pol in _PAIR_NEG:
            neg[key + (_PAIR_NEG[pol],)] = n
    out = sorted((pos[k], neg[k]) for k in pos if k in neg)
    if board is not None:
        import json
        try:
            ns = json.loads(board.with_suffix(".kicad_pro").read_text())["net_settings"]
        except (OSError, ValueError, KeyError):
            ns = {}
        taken = {x for pr in out for x in pr}
        by_class: dict[str, list[str]] = {}
        for p in ns.get("netclass_patterns") or []:
            cls, pat = p.get("netclass", ""), p.get("pattern", "")
            if re.search(r"diff|pair|usb", cls, re.I):
                by_class.setdefault(cls, []).extend(sorted(n for n in names if fnmatch.fnmatchcase(n, pat)))
        for cls, members in by_class.items():
            members = [m for m in dict.fromkeys(members) if m not in taken]
            if len(members) == 2:
                out.append((members[0], members[1]))
    return out


# a pin function token that names a fast differential interface: USB's UDP/UDM, a USB-C
# receptacle's Dp1/Dn1, D+/D-, a serdes or Ethernet TX/RX leg, LVDS, a clock pair, HDMI, MIPI
FAST_PIN = re.compile(r"^(?:U?D[PMN]\d*|D[+-]\d*|USB\w*|[TR]XD?[PN+-]?\d*[PN+-]|[TR]D[+-]|MDI?\w*[PN+-]|LVDS\w*|CLK\w*[PN+-]|HDMI\w*|MIPI\w*|ETH\w*)$", re.I)


def matched_pairs(pairs, board: Path) -> list[tuple[str, str]]:
    """The pairs among `pairs` that are matched, not coupled: by name only
    (no DIFF/PAIR/USB class holds them), and their pins name no fast
    interface, at least one pin saying what it is. A thermocouple's T+/T-
    (thermo's TC_P/TC_N on the MAX31855) is DC at microvolts: no
    impedance to hold, nothing to couple; route_diff failed on it every run
    ("terminal legs could not attach to the coupled middle"). Its two legs
    are laid single-ended, together. A pair whose pins carry no function
    stays coupled, as before."""
    import json
    from . import kicad
    try:
        ns = json.loads(board.with_suffix(".kicad_pro").read_text()).get("net_settings", {})
    except (OSError, ValueError):
        ns = {}
    classed = set()
    for p in ns.get("netclass_patterns") or []:
        if re.search(r"diff|pair|usb", p.get("netclass", ""), re.I):
            classed |= {n for pr in pairs for n in pr if fnmatch.fnmatchcase(n, p.get("pattern", ""))}
    fns = kicad.pad_functions(board)
    b = kicad.load(board)
    pins: dict[str, list[str]] = {}
    for c in b.components:
        for pad in c.pads:
            nm = b.nets.get(pad.net, "") if pad.net is not None else ""
            if nm and (c.ref, str(pad.number)) in fns:
                pins.setdefault(nm, []).append(fns[(c.ref, str(pad.number))])
    out = []
    for pr in pairs:
        said = [f for n in pr for f in pins.get(n, [])]
        tokens = [t for f in said for t in f.split("/")]
        if not (set(pr) & classed) and said and not any(FAST_PIN.match(t) for t in tokens):
            out.append(pr)
    return out


def protected(board: Path) -> set[str]:
    """The nets a route pass leaves alone by default: every ground net, and
    every net with a pour on an inner layer (a plane)."""
    sx, doc = _doc(board)
    table, names = _net_names(sx, doc)
    out = {n for n in names if GROUND.match(n)}
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        net = _net_of(z, sx, table) or (str(sx.get(z, "net_name")[1]) if sx.get(z, "net_name") else "")
        lay = sx.get(z, "layers") or sx.get(z, "layer")
        if net and lay and any(str(l).startswith("In") for l in lay[1:]):
            out.add(net)
    return out


def copper_layers(board: Path) -> int:
    """How many copper layers the board's stackup lists."""
    sx, doc = _read(board)
    lay = sx.get(doc, "layers")
    return sum(1 for n in (lay or [])[1:] if isinstance(n, list) and len(n) > 1 and str(n[1]).endswith(".Cu"))


def ground_runs(board: Path, stub: float = STUB, skip_layer: str | None = None,
                exempt: set = frozenset()) -> list[tuple[str, float, tuple[float, float]]]:
    """Every connected run of ground track longer than `stub` mm: (net, length,
    a point on it in the board frame, KiCad's Y negated). A run this short or
    shorter is a pad-to-via stub and is not counted. `skip_layer` leaves one
    layer's ground out of the count: the bottom of a 2-layer board, where
    ground is routed first on purpose (routing.md, 2 layers). `exempt`: tracks
    a `tap` line asks for, as their end points in the file's frame."""
    sx, doc = _read(board)
    table, _names = _net_names(sx, doc)
    segs: dict[str, list] = {}
    for s in (n for n in doc if isinstance(n, list) and n and n[0] in ("segment", "arc")):
        net = _net_of(s, sx, table)
        if not GROUND.match(net or ""):
            continue
        a, b = sx.floats(s, "start"), sx.floats(s, "end")
        if exempt and frozenset({(round(a[0], 3), round(a[1], 3)), (round(b[0], 3), round(b[1], 3))}) in exempt:
            continue
        lay = str(sx.get(s, "layer")[1]) if sx.get(s, "layer") else ""
        if skip_layer and lay == skip_layer:
            continue
        segs.setdefault(net, []).append(((round(a[0], 3), round(a[1], 3), lay), (round(b[0], 3), round(b[1], 3), lay)))
    runs = []
    for net, ss in segs.items():
        parent: dict = {}

        def find(k):
            parent.setdefault(k, k)
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k
        for a, b in ss:
            parent[find(a)] = find(b)
        length: dict = {}
        where: dict = {}
        for a, b in ss:
            r = find(a)
            length[r] = length.get(r, 0.0) + math.hypot(b[0] - a[0], b[1] - a[1])
            where.setdefault(r, (a[0], -a[1]))
        segs_of: dict = {}
        for a, b in ss:
            segs_of.setdefault(find(a), []).append((a, b))
        for r, L in length.items():
            if L > stub and not (len(segs_of[r]) == 1 and _pad_to_via(board, net, *segs_of[r][0], stub)) \
                    and not _drop_chain(board, net, segs_of[r], stub) and not _drop_star(board, net, segs_of[r], stub):
                runs.append((net, L, where[r]))
    return sorted(runs, key=lambda r: -r[1])


_PADS: dict = {}


def _drop_chain(board: Path, net: str, ss: list, stub: float) -> bool:
    """Two or three tracks in a plain chain on one layer from inside a pad
    of `net` to a via of `net` no more than `stub` mm off the pad's edge: a
    crowded pin's drop, out past its tip then 45 or sideways (pcb ground
    --drops, io-mcp23017's U1.10), the pad's own via as a
    straight stub is."""
    if not 2 <= len(ss) <= 3:
        return False
    deg: dict = {}
    for a, b in ss:
        for q in (a, b):
            deg[q] = deg.get(q, 0) + 1
    ends = [q for q, n in deg.items() if n == 1]
    if len(ends) != 2 or any(n > 2 for n in deg.values()):
        return False
    return _pad_to_via(board, net, ends[0], ends[1], stub)


def _drop_star(board: Path, net: str, ss: list, stub: float) -> bool:
    """Stubs from several pads of `net` meeting on one via's centre, each a
    pad's drop by itself (a straight stub or a crowded pin's two legs): the
    shared drop of a ground knot, pads within 3 mm of each other on one via
    (pcb ground --drops). Each branch is judged as a
    drop alone, so a branch past `stub` off its pad is still traced."""
    deg: dict = {}
    for a, b in ss:
        for q in (a, b):
            deg[q] = deg.get(q, 0) + 1
    hubs = [q for q, n in deg.items() if n >= 2 and _via_at(board, net, q)]
    if len(hubs) != 1:
        return False
    hub = hubs[0]
    parent: dict = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            k = parent[k]
        return k
    for a, b in ss:
        if a != hub and b != hub:
            parent[find(a)] = find(b)
    branches: dict = {}
    for a, b in ss:
        branches.setdefault(find(a if a != hub else b), []).append((a, b))
    if len(branches) < 2:
        return False
    return all(_pad_to_via(board, net, *br[0], stub) if len(br) == 1 else _drop_chain(board, net, br, stub)
               for br in branches.values())


def _via_at(board: Path, net: str, q) -> bool:
    """A via of `net` centred on `q` (the file's frame)."""
    return any(abs(x - q[0]) < 1e-3 and abs(y - q[1]) < 1e-3 for x, y in _vias(board).get(net, ()))


_VIAS: dict = {}


def _vias(board: Path) -> dict:
    """net -> its vias' centres in the file's frame, read off the board's parsed tree: a ground run's knots
    are asked one by one, and the board model they were read from was loaded again for every state of the
    file (cleanup's square measured the faders-b's ground 104 times, a load each)."""
    sx, doc = _read(board)
    got = _VIAS.get(id(doc))
    if got is None or got[0] is not doc:
        table, _names = _net_names(sx, doc)
        by: dict = {}
        for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
            at = sx.floats(v, "at")
            by.setdefault(_net_of(v, sx, table), []).append((at[0], at[1]))
        while len(_VIAS) >= 3:
            _VIAS.pop(next(iter(_VIAS)))
        got = _VIAS[id(doc)] = (doc, by)
    return got[1]


_FIXED: dict = {}     # board path -> its pads, for a caller that moves no footprint (fixed_pads)


class fixed_pads:
    """with fixed_pads(board): the board's pads read once and kept while copper alone changes (pcb
    cleanup moves tracks and vias, never a footprint), where they were loaded again for every state of
    the file."""

    def __init__(self, board: Path):
        self.key = str(Path(board).resolve())

    def __enter__(self):
        _FIXED[self.key] = None
        return self

    def __exit__(self, *exc):
        _FIXED.pop(self.key, None)
        return False


def _pads(board: Path) -> list:
    from . import kicad, near as N
    key = str(Path(board).resolve())
    if key in _FIXED and _FIXED[key] is not None:
        return _FIXED[key]
    mkey = (str(board), board.stat().st_mtime_ns, board.stat().st_size)
    if mkey not in _PADS:
        _PADS.clear()
        _PADS[mkey] = [i for i in N.items(kicad.load(board)) if i.kind == "pad"]
    if key in _FIXED:
        _FIXED[key] = _PADS[mkey]
    return _PADS[mkey]


def _pad_to_via(board: Path, net: str, a, b, stub: float) -> bool:
    """One straight track from inside a pad of `net` to a via of `net` that
    stands no more than `stub` mm off the pad's edge: the pad's own via by
    its stub, however long the pad (pcb via on two layers; an SMD
    header's 2 mm pads put the via 1.5 mm from their centres)."""
    from . import near as N
    pads, vias = _pads(board), _vias(board).get(net, ())
    for end, other in ((a, b), (b, a)):
        x, y = end[0], -end[1]                       # the file's Y down; the loader's frame negates it
        ox, oy = other[0], -other[1]
        if not any(abs(vx - end[0]) < 1e-3 and abs(vy - end[1]) < 1e-3 for vx, vy in vias):
            continue
        pt = N.Item("point", "", "", (0, 1), [((ox, oy), (ox, oy))])
        via = N.Item("point", "", "", (0, 1), [((x, y), (x, y))])
        for p in pads:
            if p.net == net and N.gap(pt, p) == 0.0 and N.gap(via, p) <= stub + 1e-6:
                return True
    return False


def ground_line(board: Path, stub: float = STUB) -> str:
    """pcb drc's line: how much ground is traced past its stubs, and where the
    longest run is. On two layers the bottom is left out: the pour's side;
    a ground run on the top is still counted."""
    two = copper_layers(board) == 2
    runs = ground_runs(board, stub, skip_layer="B.Cu" if two else None, exempt=_tap_tracks(board))
    where = "on the top" if two else ""
    if not runs:
        return f"  ground traced{(" " + where) if where else ""}: none past {stub:g} mm stubs" + ("; the bottom is the pour's side (routing.md)" if two else "")
    total = sum(L for _n, L, _p in runs)
    n, L, (x, y) = runs[0]
    # (astar gives a ground pad a via or the pour, and wires one where neither is in reach: a few short runs
    # are its way, a long one is the thing to look at)
    rule = ("ground is the pour's: astar wires a pad the pour does not reach, on the side it pours no ground (~/tools/pcb/docs/routing.md)" if two else
            "ground is the plane's and the outer pours': astar wires a pad where no via fits beside it; look at a long run (~/tools/pcb/docs/routing.md)")
    return (f"  ground traced{(" " + where) if where else ""}: {total:.1f} mm in {len(runs)} run(s) past {stub:g} mm stubs, the longest {L:.1f} mm of {n} "
            f"at {x:.2f},{y:.2f}; {rule}")


def _tap_tracks(board: Path) -> set:
    """The tracks of every ground tap run (a block's ground off its star
    point), each as its two end points in the file's frame: a tap line asks
    for that ground track."""
    from . import kicad, route, taps as T
    try:
        taps, _n = T.read(board)
        if not taps:
            return set()
        b = kicad.load(board)
        out = set()
        for t in taps:
            P = route.find_pad(b, t.pin)[1]
            if not GROUND.match(b.nets.get(P.net, "") or ""):
                continue
            cu = T.pin_copper(b, P.net, t.pin, t.pad, mates=T.shared(taps, t))
            if cu["pads"]:
                continue                                 # a broken tap's copper is ground track like any other
            for a, z, _l, _w in cu["segs"]:
                out.add(frozenset({(round(a[0], 3), round(-a[1], 3)), (round(z[0], 3), round(-z[1], 3))}))
        return out
    except (Exception, SystemExit):                      # noqa: BLE001  the grade never fails on a tap it cannot read
        return set()


def cleanup_line(board: Path) -> str:
    """pcb drc's line for what `pcb cleanup` would still find: staircases and
    detours, counted read-only by cleanup.stairs and cleanup.detours on the
    board as saved, so a board routed without the cleanup says so in its
    grade. Those cleanup's last run left (no shorter shape cleared DRC)
    are named where they are, not sent back to cleanup."""
    from . import cleanup, cli
    st, dt = cleanup.left_items(board)
    if not st and not dt:
        return "  cleanup: none"
    gone = cleanup.declined(board)
    new = [i for i in st + dt if i["key"] not in gone]
    left = [i for i in st + dt if i["key"] in gone]
    nst, ndt = sum(i["key"] not in gone for i in st), sum(i["key"] not in gone for i in dt)
    where = lambda items: "; ".join(f"{i['net']} at ({i['at'][0]:g}, {i['at'][1]:g}) {i['layer']}" for i in items[:6]) + (" ..." if len(items) > 6 else "")
    is_astar = (cli._work(board) / f"{board.stem}.astar-findings.json").is_file()
    out = []
    if new:
        if is_astar:
            out.append(f"  cleanup: {nst} staircase(s), {ndt} detour(s) (routed by pcb astar, whose copper needs no cleanup)")
        else:
            out.append(f"  cleanup: {nst} staircase(s), {ndt} detour(s); run pcb cleanup {board}")
    if left:
        lst, ldt = len(st) - nst, len(dt) - ndt
        out.append(f"  cleanup: {lst} staircase(s), {ldt} detour(s) pcb cleanup left (no shorter shape clears DRC): {where(left)}")
    return "\n".join(out)


PLANE_REACH = 1.5    # mm: a via this near a surface pad's centre is that pad's way to its plane


def planes_line(board: Path) -> str:
    """pcb drc's line for each plane net that is not ground (a pour on an inner layer): its surface pads
    with no via of the net within PLANE_REACH, and its track on the outer layers. A plane net's pads
    go down by a via each (astar's drops, or `pcb via BOARD NET`). The control board's +3.3V,
    poured on In2, was once routed whole on F.Cu with two vias down: that is what the line is for."""
    from . import kicad
    sx, doc = _doc(board)
    table, _names = _net_names(sx, doc)
    planes = sorted(n for n in protected(board) if not GROUND.match(n))
    if not planes:
        return "  planes: no rail on an inner pour"
    b = kicad.load(board)
    vias = {}
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        at = sx.get(v, "at")
        vias.setdefault(_net_of(v, sx, table), []).append((float(at[1]), float(at[2])))
    traced = {}
    for t in (n for n in doc if isinstance(n, list) and n and n[0] == "segment"):
        lay = str(sx.get(t, "layer")[1])
        if lay in ("F.Cu", "B.Cu"):
            a, z = sx.get(t, "start"), sx.get(t, "end")
            traced[_net_of(t, sx, table)] = traced.get(_net_of(t, sx, table), 0.0) + math.dist(
                (float(a[1]), float(a[2])), (float(z[1]), float(z[2])))
    out = []
    for net in planes:
        pads = [(c, p) for c in b.components for p in c.pads
                if b.nets.get(p.net) == net and not p.style.through]
        bare = [f"{c.ref}.{p.number}" for c, p in pads
                if not any(math.dist((p.x, -p.y), v) <= PLANE_REACH for v in vias.get(net, []))]
        mm = traced.get(net, 0.0)
        if bare or mm > 0.5 * len(pads) * PLANE_REACH:
            out.append(f"{net}: {len(bare)} of {len(pads)} surface pads with no via to its plane, {mm:.0f} mm traced "
                       f"on F.Cu/B.Cu ({', '.join(bare[:6])}{' ...' if len(bare) > 6 else ''}); "
                       f"a plane net's pads go down by a via each: astar wires one where no via fits within its stub, "
                       f"and shares a via already there (~/tools/pcb/docs/routing.md)")
    return "  planes: " + ("; ".join(out) if out else "every rail's pads reach their plane by a via")


SPOKES = 4           # KiCad joins a round pad to a pour by four spokes (X or cross)


def _inside(x: float, y: float, pts: list[tuple[float, float]]) -> bool:
    hit = False
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def solder_heat(board: Path) -> list[dict]:
    """Every through-hole pad joined to a pour of its own net more heavily than the house spokes
    (kicad.SPOKE_WIDTH, 10 mil, four of them): its connection on each pour layer and the copper width
    that leaves the pad into pours, summed over layers (a solid join counts the pad's rim, pi x size).
    A spoke wider than 10 mil is set on purpose for current (pour --pads); this measures what it costs
    at the iron. A pour counts where its outline holds the pad's centre (outline, not fill)."""
    from . import kicad
    sx, doc = _doc(board)
    table, _names = _net_names(sx, doc)
    pours = []
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        if sx.get(z, "keepout") is not None:
            continue
        net = _net_of(z, sx, table) or (str(sx.get(z, "net_name")[1]) if sx.get(z, "net_name") else "")
        lay = sx.get(z, "layers") or sx.get(z, "layer")
        poly = sx.get(z, "polygon")
        if not (net and lay and poly is not None and sx.get(poly, "pts") is not None):
            continue
        pts = [(float(q[1]), float(q[2])) for q in sx.get(poly, "pts")[1:] if isinstance(q, list) and q[0] == "xy"]
        cp = sx.get(z, "connect_pads")
        mode = "thermal"
        if cp is not None and len(cp) > 1 and not isinstance(cp[1], list):
            mode = {"yes": "solid", "no": "none"}.get(str(cp[1]), "thermal")
        fill = sx.get(z, "fill")
        w = sx.get(fill, "thermal_bridge_width") if fill is not None else None
        pours.append((net, [str(l) for l in lay[1:]], pts, mode, float(w[1]) if w is not None else 0.5))
    out = []
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        ref = next((str(q[2]) for q in fp if isinstance(q, list) and q[:2] == ["property", "Reference"]), "?")
        fx, fy, rot = kicad.fp_at(fp)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        fzc = sx.get(fp, "zone_connect")
        for pad in (q for q in fp if isinstance(q, list) and q and q[0] == "pad" and len(q) > 2 and q[2] == "thru_hole"):
            net = _net_of(pad, sx, table)
            if not net:
                continue
            pa, size = sx.get(pad, "at"), sx.get(pad, "size")
            px, py = float(pa[1]), float(pa[2])
            x, y = fx + px * c + py * s, fy - px * s + py * c
            zc = sx.get(pad, "zone_connect") or fzc
            pw = sx.get(pad, "thermal_bridge_width") or sx.get(pad, "thermal_width")
            joins, total = [], 0.0
            for pnet, lays, pts, mode, zw in pours:
                if pnet != net or not _inside(x, y, pts):
                    continue
                m = {0: "none", 1: "thermal", 2: "solid"}.get(int(zc[1]), mode) if zc is not None else mode
                if m == "none":
                    continue
                w = float(pw[1]) if pw is not None else zw
                per = math.pi * float(size[1]) if m == "solid" else SPOKES * w
                for l in lays:
                    joins.append((l, m, w))
                    total += per
            heavy = [j for j in joins if j[1] == "solid" or j[2] > kicad.SPOKE_WIDTH + 1e-6]
            if heavy:
                # (drill 1.0), or a slot's (drill oval 0.6 1.2): the slot's width, the tool that cuts it
                dr = [float(v) for v in (sx.get(pad, "drill") or [])[1:] if not isinstance(v, list) and str(v) != "oval"]
                out.append({"pad": f"{ref}.{pad[1]}", "net": net, "drill": min(dr) if dr else 0.0,
                            "layers": [j[0] for j in joins], "join": "solid" if any(j[1] == "solid" for j in joins) else "spokes",
                            "spoke_mm": max(j[2] for j in joins), "copper_mm": round(total, 2),
                            "house_mm": round(SPOKES * kicad.SPOKE_WIDTH * len(joins), 2)})
    return out


def solder_line(board: Path) -> str:
    """pcb drc's line for hand soldering: each through-hole pin heavier into its pours than house spokes.
    The control board's J5 and J6 carried 1 mm spokes on three ground layers, 12 mm of copper into the
    planes per pin, and were very hard to hand-solder."""
    rows = solder_heat(board)
    if not rows:
        return "  hand solder: every through-hole pin meets its pours on 10 mil spokes"
    rows.sort(key=lambda r: -r["copper_mm"])
    one = lambda r: (f"{r['pad']} {r['net']} " + ("solid" if r["join"] == "solid" else f"{r['spoke_mm']:g} mm x{SPOKES}")
                     + f" on {len(r['layers'])} layers, {r['copper_mm']:.1f} mm (house {r['house_mm']:.1f})")
    return (f"  warning  hand solder: {len(rows)} through-hole pin(s) heavier into their pours than 10 mil spokes, "
            f"slow under an iron: " + "; ".join(one(r) for r in rows[:6]) + (" ..." if len(rows) > 6 else "")
            + "; pcb pour BOARD --spokes --spoke-width 10 --nets NET --pads REF.PIN sets them back where current allows")


def grade(board: Path, stub: float = STUB) -> str:
    """The house lines pcb drc prints after KiCad's DRC: ground traced, planes, hand solder, cleanup, taps."""
    from . import taps
    return (ground_line(board, stub) + "\n" + planes_line(board) + "\n" + solder_line(board) + "\n" + cleanup_line(board)
            + "\n" + taps.grade_line(board))
