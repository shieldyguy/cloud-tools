# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb astar BOARD --moves: what the route says of the bypass capacitors and the pins they serve.

After the route, from the route's own plan (its "bypass" table: every stated pin-to-capacitor pair,
its track's length between the two pads' copper and that length's inductance, whether its net has a
pour under both pads) and the board's footprints. No route is run for it and no part is moved.

  a line per chip side: how many capacitors the circuit file's bypass lines state for that side's
  pins, how much of the pin row those pins span, and how much row the parts' courtyards take side by
  side: a side whose parts take more row than its pins span cannot have each part at its pin;

  a line for each laid pair whose net has no pour under its pads: its loop is the track's, and a
  pour of that net there would be the shorter way;

  a line for each pair with a track, the largest loop first: the track's length between its two
  pads' copper (astar measures the track as its job lays it; what of it lies on either pad is not
  counted) and that length's loop, and the capacitor's own (`cap_nh`: its body as a strip over the
  plane under it), which the chip sees too.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path


def over_plane_nh_mm(width: float, h: float) -> float:
    """Loop inductance per mm of a strip `h` over a plane, nH/mm: its impedance in air over the speed of
    light (Wheeler; Hammerstad 1975). astar's src/estimate.rs has the same."""
    u = width / h
    z0 = 60.0 * math.log(8.0 / u + u / 4.0) if u <= 1.0 else 120.0 * math.pi / (u + 1.393 + 0.667 * math.log(u + 1.444))
    return z0 / 299.792458


def plane_gap(board_text: str, back: bool) -> float | None:
    """mm from an outer layer's copper down to the next copper layer, from the board's stackup: that
    layer's copper and the dielectric under it."""
    st = re.search(r"\(stackup([\s\S]*?)\n\t\t\)\n", board_text)
    if not st:
        return None
    lay = re.findall(r'\(layer "([^"]+)"[\s\S]*?\(thickness ([\d.]+)', st.group(1))
    cu = [i for i, (n, _t) in enumerate(lay) if n.endswith(".Cu")]
    if len(cu) < 2:
        return None
    a, b = (cu[-1], cu[-2]) if back else (cu[0], cu[1])
    return float(lay[a][1]) + sum(float(lay[i][1]) for i in range(min(a, b) + 1, max(a, b)))


def cap_nh(fp: dict, gap: float) -> float:
    """A two-pad part's own loop, nH: its body as a strip its own width, as long as the body, over the
    plane under it. The current runs somewhere in the body's stack of plates; at its foot (0.1 mm up,
    the termination's own thickness) the figure is at its least, and that is the one taken. The body is
    the footprint's Fab outline, else pad centre to pad centre by a pad's width."""
    (ax, ay), (bx, by) = list(fp["local"].values())[:2]
    if fp.get("fab"):
        x0, y0, x1, y1 = fp["fab"]
        l, w = max(x1 - x0, y1 - y0), min(x1 - x0, y1 - y0)
    else:
        l, w = math.hypot(ax - bx, ay - by), min(min(p[3], p[4]) for p in fp["pads"].values())
    return l * over_plane_nh_mm(w, gap + 0.1)


def fig(x: dict) -> str:
    """A pair row's track as words: its length between the two pads' copper (the row's `mm`: what of
    the track lies on either pad is not counted) and that length's loop. A track the board came with
    has no length or loop in the table."""
    return f"{x['mm']:.1f} mm between its pads, {x['nh']:.2f} nH" if x.get("nh") is not None and x.get("mm") is not None else "a track the board came with"


def footprints(path: Path) -> dict[str, dict]:
    """Each footprint of a board file: place, turn, side, lock, its pads (where they stand, net, size),
    their places in the footprint's own frame, and its courtyard's box in that frame."""
    b = path.read_text()
    out: dict[str, dict] = {}
    for m in re.finditer(r"\n\t\(footprint ", b):
        s = m.start()
        fp = b[s:b.find("\n\t)\n", s)]
        ref = re.search(r'\(property "Reference" "([^"]+)"', fp)
        at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", fp)
        lay = re.search(r'\n\t\t\(layer "([^"]+)"\)', fp)
        if not (ref and at and lay):
            continue
        x, y, r = float(at.group(1)), float(at.group(2)), float(at.group(3) or 0)
        a = math.radians(r)
        pads, local = {}, {}
        for p in re.finditer(r'\(pad "([^"]*)" (\w+) (\w+)\s*\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)\s*\(size ([-\d.]+) ([-\d.]+)\)([\s\S]*?)(?=\n\t\t\(pad |\Z)', fp):
            px, py = float(p.group(4)), float(p.group(5))
            n = re.search(r'\(net \d+ "([^"]+)"\)|\(net "([^"]+)"\)', p.group(9))
            pads[p.group(1)] = (x + px * math.cos(a) + py * math.sin(a), y - px * math.sin(a) + py * math.cos(a),
                                (n.group(1) or n.group(2)) if n else "", float(p.group(7)), float(p.group(8)))
            local[p.group(1)] = (px, py)
        cy = [(float(u), float(v)) for t in re.finditer(r'\(fp_(?:line|rect)\s*\(start ([-\d.]+) ([-\d.]+)\)\s*\(end ([-\d.]+) ([-\d.]+)\)(?:(?!\(fp_).)*?\(layer "[FB]\.CrtYd"\)', fp, re.S)
              for u, v in ((t.group(1), t.group(2)), (t.group(3), t.group(4)))]
        cy += [(float(u), float(v)) for t in re.finditer(r'\(fp_poly\s*\(pts((?:\s*\(xy [-\d.]+ [-\d.]+\))+)\s*\)(?:(?!\(fp_).)*?\(layer "[FB]\.CrtYd"\)', fp, re.S)
               for u, v in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", t.group(1))]
        crt = (min(c[0] for c in cy), min(c[1] for c in cy), max(c[0] for c in cy), max(c[1] for c in cy)) if cy else None
        fb = [(float(u), float(v)) for t in re.finditer(r'\(fp_(?:line|rect)\s*\(start ([-\d.]+) ([-\d.]+)\)\s*\(end ([-\d.]+) ([-\d.]+)\)(?:(?!\(fp_).)*?\(layer "[FB]\.Fab"\)', fp, re.S)
              for u, v in ((t.group(1), t.group(2)), (t.group(3), t.group(4)))]
        fb += [(float(u), float(v)) for t in re.finditer(r'\(fp_poly\s*\(pts((?:\s*\(xy [-\d.]+ [-\d.]+\))+)\s*\)(?:(?!\(fp_).)*?\(layer "[FB]\.Fab"\)', fp, re.S)
               for u, v in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", t.group(1))]
        fab = (min(c[0] for c in fb), min(c[1] for c in fb), max(c[0] for c in fb), max(c[1] for c in fb)) if fb else None
        out[ref.group(1)] = dict(x=x, y=y, rot=r, layer=lay.group(1), locked=bool(re.search(r"\n\t\t\(locked yes\)|\n\t\tlocked", fp[:400])),
                                 pads=pads, local=local, crt=crt, fab=fab)
    return out


def side_of(chip: dict, pin: str) -> tuple[int, int, dict]:
    """The row a chip's pin stands in: the axis it lies across (0: a column of pins on a left or right
    side, 1: a row on a top or bottom side), which way is out, and the row's pads."""
    cx = sum(v[0] for v in chip["pads"].values()) / len(chip["pads"])
    cy = sum(v[1] for v in chip["pads"].values()) / len(chip["pads"])
    p = chip["pads"][pin]
    d = (p[0] - cx, p[1] - cy)
    ax = 0 if abs(d[0]) > abs(d[1]) else 1
    return ax, (1 if d[ax] > 0 else -1), {k: v for k, v in chip["pads"].items() if abs(v[ax] - p[ax]) < 0.05}


def pairs_of(args: list[str], flags: tuple[str, ...] = ("--bypass", "--near")) -> list[tuple[str, str]]:
    """The (PAD, PIN) pairs of astar's --bypass and --near."""
    out = []
    for flag in flags:
        if flag in args:
            out += [tuple(x.split("=", 1)) for x in args[args.index(flag) + 1].split(",") if "=" in x]
    return out


def rows(f: dict[str, dict], args: list[str]) -> list[dict]:
    """Each chip side that two or more two-pad parts on the chip's side of the board are stated for (--bypass):
    the parts, the stretch of pin row their pins span, and the row their courtyards take side by side
    lying outward (each courtyard's width across the part)."""
    sides: dict[tuple, dict] = {}
    for pad, to in pairs_of(args, ("--bypass",)):
        (r, _n), (chip, pin) = pad.split(".", 1), to.split(".", 1)
        if r == chip or r not in f or chip not in f or pin not in f[chip]["pads"] or len(f[chip]["pads"]) < 3:
            continue
        if len(f[r]["pads"]) != 2 or f[r]["layer"] != f[chip]["layer"] or not f[r]["crt"]:
            continue
        ax, sg, row = side_of(f[chip], pin)
        if len(row) < 2:
            continue
        s = sides.setdefault((chip, ax, sg), dict(chip=chip, row=row, ax=ax, parts={}, pins=set()))
        s["parts"][r] = f[r]["crt"][3] - f[r]["crt"][1]
        s["pins"].add(pin)
    out = []
    for s in sides.values():
        if len(s["parts"]) < 2:
            continue
        along = sorted(v[1 - s["ax"]] for v in s["row"].values())
        pitch = min(b - a for a, b in zip(along, along[1:]))
        at = [s["row"][p][1 - s["ax"]] for p in s["pins"]]
        out.append(dict(chip=s["chip"], pins=sorted(s["pins"], key=lambda p: (len(p), p)), parts=sorted(s["parts"]),
                        span=max(at) - min(at) + pitch, row=along[-1] - along[0] + pitch, take=sum(s["parts"].values())))
    return out


def report(board: Path, plan: Path, args: list[str], say=print) -> None:
    """The lines (the module's text) for `board` as routed and the plan its route wrote."""
    table = json.loads(plan.read_text()).get("bypass") if plan.is_file() else None
    if table is None:
        say("astar: moves: this astar's plan has no table of the bypass pairs (\"bypass\"): nothing to say")
        return
    f = footprints(board)
    for s in rows(f, args):
        full = "; more than the pins span, so not every part can stand at its pin" if s["take"] > s["span"] else ""
        say(f"astar: moves: {s['chip']} pins {s['pins'][0]} to {s['pins'][-1]}: {len(s['parts'])} capacitors ({' '.join(s['parts'])}) are stated for "
            f"{s['span']:.1f} mm of a pin row {s['row']:.1f} mm long and take {s['take']:.1f} mm side by side{full}")
    order = sorted(table, key=lambda x: -(x["nh"] or 0))
    for x in order:
        if x["laid"] and x.get("pour") is False:
            say(f"astar: moves: {x['cap']}={x['pin']} ({x['net']}): {fig(x)}, and no pour of {x['net']} under its pads: a pour there is the shorter way")
    text = board.read_text()
    gaps = {False: plane_gap(text, False), True: plane_gap(text, True)}
    for x in order:
        if not x["laid"] or x["nh"] is None or not x["mm"]:
            continue
        ref = x["cap"].split(".")[0]
        gap = gaps[x["cap_layer"].startswith("B")]
        own = f", the capacitor's own {cap_nh(f[ref], gap):.2f} nH" if ref in f and gap is not None and len(f[ref]["pads"]) == 2 else ""
        say(f"astar: moves: {x['cap']}={x['pin']} ({x['net']}): track {fig(x)}{own}")
