# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch pull for a KiCad-saved sheet: placements, ports and wires back
into layout.json.

KiCad keeps a placed symbol's rotation and mirror on the instance and
its library id names the variant sch baked (NAME_r1, NAME_r2f), so a
part's angle is the variant's plus what KiCad added, and what an
earlier pull already took in is remembered (`absorbed`). A label or a
power symbol is pinned to the pin its wire reaches, at its offset from
that pin's tip, so it moves with the part. KiCad wires are two-point
segments; chains through a bare joint are merged back into the
polylines the router draws, ends by pin, port or a vertex of another
wire. The sheet frame is layout.json's `kicad_frame`, written by every
build, so the page never moves under an edited sheet.
"""
from __future__ import annotations

import datetime
import json
import math
import re
from pathlib import Path

from .kicad_in import SheetView, contents
from .model import GRID

_VAR = re.compile(r"_r([0-3])(f?)$")


def _frame(data: dict, sheet: Path, c=None, notes: list[str] | None = None) -> tuple[float, float]:
    """The sheet's origin in layout terms. `kicad_frame` when the build
    wrote one; else measured: every placed part's offset between the
    sheet and layout.json, and the offset most parts share is the frame
    (a part moved by hand disagrees, the rest agree exactly). Fewer than
    two agreeing parts is a refusal, not a guess: the frame
    was recomputed from the layout and came out 3 x 4 grids off on the
    flux module, so every part read as moved."""
    kf = data.get("kicad_frame")
    if kf:
        return float(kf[0]), float(kf[1])
    c = c if c is not None else contents(sheet)
    placements = data.get("placements") or {}
    votes: dict[tuple[float, float], int] = {}
    for sy in c.symbols:
        pl = placements.get(sy.ref)
        if pl is None:
            continue
        k = (round(sy.x - pl["x"], 2), round(pl["y"] - sy.y, 2))
        votes[k] = votes.get(k, 0) + 1
    if not votes or max(votes.values()) < 2:
        raise SystemExit(f"{sheet.name}: layout.json has no kicad_frame and no two parts share an offset to measure it from; "
                         "sch build writes the frame, then pull")
    (ox, oy), n = max(votes.items(), key=lambda kv: kv[1])
    if notes is not None:
        notes.append(f"frame ({ox}, {oy}) measured from {n} of {len(placements)} parts at their built place (no kicad_frame in layout.json)")
    return ox, oy


def _merge_chains(segs: list[list[list[float]]], stops: set[tuple[float, float]], junctions: set | None = None) -> list[list[list[float]]]:
    """Two-point segments into polylines, the way layout.json keeps them: a
    through-wire is one polyline and a branch is a wire that ends on it.
    A joint where two ends meet and nothing else sits (no pin tip, label
    or third wire) is a bend. Where three or more ends meet, the two that
    run straight through each other are one wire and the rest are
    branches; three wire ends left meeting at a point were re-attached on
    load and 25 of the flux module's 52 nets came out with jogs. A stop is never crossed. At a KiCad junction item the
    same holds with any number of ends, and only one through-line is
    made: a replayed sheet splits its wires at every junction, so four
    ends meet there, and merging both pairs made two crossing wires with
    no join (+5V lost L1 on the flux module)."""
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    junctions = junctions or set()
    merged_at: set = set()
    ends: dict[tuple, list[int]] = {}
    for i, s in enumerate(segs):
        ends.setdefault(key(s[0]), []).append(i); ends.setdefault(key(s[-1]), []).append(i)
    def direction(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = max(abs(dx), abs(dy)) or 1.0
        return (round(dx / n, 6), round(dy / n, 6))
    used = [False] * len(segs)
    out = []
    for i in range(len(segs)):
        if used[i]:
            continue
        used[i] = True
        pts = [list(p) for p in segs[i]]
        for side in (1, 0):                                    # grow from the end, then from the start
            while True:
                tip = pts[-1] if side else pts[0]
                prev = pts[-2] if side else pts[1]
                k = key(tip)
                if k in stops:
                    break
                cands = [j for j in ends.get(k, []) if not used[j]]
                here = len(ends.get(k, []))
                if not cands:
                    break
                if here == 2 and k not in junctions:
                    j = cands[0]                              # a bend or a straight run: one wire either way
                else:
                    if k in merged_at or (k in junctions and here < 3):
                        break                                 # the through-line is already made, or both ends here are branches
                    heading = direction(prev, tip)
                    straight = [j for j in cands if direction(tip, segs[j][1] if key(segs[j][0]) == k else segs[j][0]) == heading]
                    if len(straight) != 1:
                        break                                 # no single through-line: this wire ends here, the others branch onto it
                    j = straight[0]
                    merged_at.add(k)
                used[j] = True
                nxt = segs[j][1] if key(segs[j][0]) == k else segs[j][0]
                if side:
                    pts.append(list(nxt))
                else:
                    pts.insert(0, list(nxt))
        out.append(pts)
    return out



def pick_pin(found: list, direct: list, pins: list, net: str, was: dict, key):
    """Which pin a label is pinned to, among the tips its wires reach.
    The pin whose own segment ends on the label wins (`direct`). Failing
    that, the pin the layout already had this label on, if the wires
    still reach it: a label on J5's run stayed J5's when the dock's
    bleed resistor R17 teed into that run nearer to the label, and the
    nearest-by-air pick moved it onto R17.2, where the router then
    redrew the person's wires. Failing that, the nearest by air.
    `pins` is the (ref, num) of each entry of `found`, in order."""
    if direct:
        return min(direct, key=key)
    kept = [e for e, pin in zip(found, pins) if (tuple(pin), net) in was]
    return min(kept or found, key=key)

def pull(sheet: Path, layout_path: Path, circuit=None, page: str | None = None) -> list[str]:
    """The sheet into layout.json. With the circuit, an unlabelled net
    is named as the circuit names it, so a wire's net and a flag's net
    are the names the build knows (without it, N$k). With `page`, the
    sheet is one page of a project: its placements, ports and wires carry
    the page, its frame sits in `kicad_frames[page]`, and the other pages'
    entries are left as they are."""
    c = SheetView(sheet, circuit).c                      # connectivity run: every wire knows its net
    data = json.loads(layout_path.read_text()) if layout_path.exists() else {"placements": {}, "blocks": {}, "pinned_ports": [], "wires": []}
    notes, moved, new = [], 0, 0
    mine = (lambda e: True) if page is None else (lambda e: e.get("page") == page)
    if page is None:
        ox, oy = _frame(data, sheet, c, notes)
        data["kicad_frame"] = data.get("kicad_frame") or [ox, oy, ["A3", 420.0, 297.0]]
    else:
        frames = data.setdefault("kicad_frames", {})
        fdata = {"kicad_frame": frames.get(page),
                 "placements": {r: p for r, p in (data.get("placements") or {}).items() if mine(p)}}
        ox, oy = _frame(fdata, sheet, c, notes)
        frames[page] = frames.get(page) or [ox, oy, ["A4", 297.0, 210.0]]
    L = lambda X, Y: (X - ox, Y + oy)                          # scene (x, -y_sheet) -> layout (x, y up)
    placements = data.setdefault("placements", {})
    # a part the writer drew as another's entry turned (pull.sheet_folds)
    # stands at its instance less the fold, the placement it was written
    # from; read as the instance alone it took the entry's pose and the
    # replay's own symbol, the entry turned back, stood turned twice
    from .pull import sheet_folds
    folds = sheet_folds(sheet, layout_path) if layout_path.exists() else {}
    for sy in c.symbols:
        x, y = L(sy.x, sy.y)
        m = _VAR.search(sy.lib_name)
        base_q, base_f = (int(m.group(1)), bool(m.group(2))) if m else (0, False)
        # the instance is KiCad's turn and mirror on top of the variant sch baked (NAME_r1, _r2f).
        # KiCad turns first and mirrors in the sheet's frame after; a mirror in that frame reverses
        # every turn under it (F.R(a) = R(-a).F), and (mirror x) is (mirror y) turned half way.
        # So the part's angle is read whole from variant and instance, and a second pull of the
        # same sheet finds nothing to add (kicad_in.instance_point; measured)
        flip = sy.mirror_x or sy.mirror_y
        total = base_q * 90.0 + sy.angle
        if flip:
            total = -total
        if sy.mirror_x:
            total += 180.0
        angle = math.radians(total % 360.0)
        hflip = base_f != flip
        if sy.ref in folds:
            turn, mirrored = folds[sy.ref]
            hflip = hflip != mirrored
            angle = (angle + turn if hflip else angle - turn) % (2 * math.pi)
        old = placements.get(sy.ref)
        if old is None:
            placements[sy.ref] = {"x": x, "y": y, "angle": angle, "hflip": hflip, "text_side": 1, "absorbed": [sy.angle, flip], "texts": sy.texts}
            if page:
                placements[sy.ref]["page"] = page
            new += 1
            continue
        if page:
            old["page"] = page
        seen_ang, seen_flip = old.get("absorbed") or [0.0, False]
        d_ang = (sy.angle - seen_ang) % 360
        if d_ang > 180:
            d_ang -= 360
        was = (old.get("angle", 0.0) % (2 * math.pi), bool(old.get("hflip")))
        if abs(old["x"] - x) > 1e-6 or abs(old["y"] - y) > 1e-6 or abs(was[0] - angle % (2 * math.pi)) > 1e-9 or was[1] != hflip:
            moved += 1
        old["x"], old["y"] = x, y
        if abs(d_ang) > 1e-9:
            notes.append(f"{sy.ref}: rotated {d_ang:g} deg in KiCad")
        old["angle"], old["hflip"] = angle, hflip
        old["texts"] = sy.texts                            # Reference and Value where the person left them
        if flip != seen_flip:
            notes.append(f"{sy.ref}: mirrored in KiCad")
        old["absorbed"] = [sy.angle, flip]

    # a part's pin text switch (`sch edit "numbers J3"`) rides in its entry's
    # name; the sheet says which parts carry one
    from .kicad_out import pin_text_of
    shown = dict(data.get("pin_text") or {})
    for sy in c.symbols:
        base = re.sub(r"(?<=\d)[A-Z]$", "", sy.ref)
        said = pin_text_of(sy.lib_name)
        if said:
            shown[base] = said
        else:
            shown.pop(base, None)
    if shown:
        data["pin_text"] = shown
    else:
        data.pop("pin_text", None)

    # ports: each label or power symbol, the pin its wires reach
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    tips = {key(t): pin for pin, t in c.pin_tips.items()}
    segs = [[list(p) for p in w] for w in c.wires]
    ends: dict[tuple, list[int]] = {}
    for i, s in enumerate(segs):
        ends.setdefault(key(s[0]), []).append(i); ends.setdefault(key(s[-1]), []).append(i)
    def through(pt):
        """Segments with an end at pt, and segments pt lies inside: a stub
        that tees into the middle of a wire is one net with it (a label's
        stub on the flux module, HYST's on the LFO)."""
        out = list(ends.get(pt, []))
        for i, s in enumerate(segs):
            a, b = s[0], s[-1]
            if i in out:
                continue
            on = (abs(a[0] - b[0]) < 1e-6 and abs(pt[0] - a[0]) < 1e-3 and min(a[1], b[1]) - 1e-3 <= pt[1] <= max(a[1], b[1]) + 1e-3) or \
                 (abs(a[1] - b[1]) < 1e-6 and abs(pt[1] - a[1]) < 1e-3 and min(a[0], b[0]) - 1e-3 <= pt[0] <= max(a[0], b[0]) + 1e-3)
            if on:
                out.append(i)
        return out
    def reach(start):
        if start in tips:                                  # a port on the pin tip itself: no wire between
            return [start], [start]
        seen_w, todo, found, direct = set(), [start], [], []
        first = True
        while todo:
            pt = todo.pop()
            for i in through(pt):
                if i in seen_w:
                    continue
                seen_w.add(i)
                for e in (key(segs[i][0]), key(segs[i][-1])):
                    if e == pt:
                        continue
                    if e in tips:
                        found.append(e)
                        if first:
                            direct.append(e)
                    else:
                        todo.append(e)
            first = False
        return found, direct
    ports_in = [(po.net, po.kind, po.x, po.y, po.angle) for po in c.ports]
    was = {(tuple(p["pin"]), p["net"]): (p["x"], p["y"]) for p in data.get("pinned_ports", []) if mine(p)}
    pinned, port_pin, unwired, pmoved, repinned = [], {}, [], 0, []
    for net, kind, X, Y, angle in ports_in:
        found, direct = reach(key((X, Y)))
        if not found:
            unwired.append(net)
            continue
        m = pick_pin(found, direct, [tips[e] for e in found], net, was, key=lambda e: math.hypot(e[0] - X, e[1] - Y))
        ref, num = tips[m]
        px, py = L(X, Y); tx, ty = L(*m)
        entry = {"pin": [ref, num], "net": net, "kind": kind, "x": px, "y": py, "angle": angle,
                 "dx": round((px - tx) / GRID), "dy": round((py - ty) / GRID)}
        k = (tuple(entry["pin"]), net)
        if k in was and (abs(was[k][0] - px) > 1e-6 or abs(was[k][1] - py) > 1e-6):
            pmoved += 1
        elif k not in was:
            repinned.append(f"{net} on {ref}.{num}")
        port_pin[key((X, Y))] = [ref, num]
        if page:
            entry["page"] = page
        pinned.append(entry)
    data["pinned_ports"] = [p for p in data.get("pinned_ports", []) if not mine(p)] + pinned
    if unwired:
        notes.append(f"{len(unwired)} ports wired to nothing, not pinned: {', '.join(sorted(set(unwired)))}")
    if repinned:
        notes.append(f"{len(repinned)} ports on pins the layout did not have: " + ", ".join(repinned))

    # wires: chains merged, ends by pin / port / a vertex of another wire. A joint
    # where a third wire passes through is a junction, not a bend: merged over,
    # the +5V stub on the flux module lost its junction and KiCad read the run to
    # L1 as a dead end. KiCad joins a T only through a junction item.
    def passes_through(pt, skip):
        for i, s in enumerate(segs):
            if i in skip:
                continue
            a, b = s[0], s[-1]
            if key(a) == pt or key(b) == pt:
                continue
            on = (abs(a[0] - b[0]) < 1e-6 and abs(pt[0] - a[0]) < 1e-3 and min(a[1], b[1]) - 1e-3 <= pt[1] <= max(a[1], b[1]) + 1e-3) or \
                 (abs(a[1] - b[1]) < 1e-6 and abs(pt[1] - a[1]) < 1e-3 and min(a[0], b[0]) - 1e-3 <= pt[0] <= max(a[0], b[0]) + 1e-3)
            if on:
                return True
        return False
    stops = set(tips) | set(port_pin) | {pt for pt, idx in ends.items() if len(idx) == 2 and passes_through(pt, set(idx))}
    polys = _merge_chains(segs, stops, {key(p) for p in c.junctions})
    net_of = {}
    for name, ws in c.wire_nets.items():
        for w in ws:
            net_of[key(w[0])] = name; net_of[key(w[-1])] = name
    wires = [{"net": net_of.get(key(p[0])) or net_of.get(key(p[-1])) or "?", "points": [list(L(*q)) for q in p], "_pts": p} for p in polys]
    def end_of(pt, wi):
        k = key(pt)
        if k in port_pin:                                  # before tips: a build puts its PWR_FLAG on a port
            return ["port", *port_pin[k]]
        if k in tips:
            return ["pin", *tips[k]]
        for j, w in enumerate(wires):
            if j == wi:
                continue
            tgt = w["_pts"]
            for si, (a, b) in enumerate(zip(tgt, tgt[1:])):
                on = (abs(a[0] - b[0]) < 1e-6 and abs(pt[0] - a[0]) < 1e-3 and min(a[1], b[1]) - 1e-3 <= pt[1] <= max(a[1], b[1]) + 1e-3) or \
                     (abs(a[1] - b[1]) < 1e-6 and abs(pt[1] - a[1]) < 1e-3 and min(a[0], b[0]) - 1e-3 <= pt[0] <= max(a[0], b[0]) + 1e-3)
                if on:
                    at = next((i + 1 for i, q in enumerate(tgt) if key(q) == k), None)
                    if at is None:
                        tgt.insert(si + 1, [pt[0], pt[1]]); w["points"].insert(si + 1, list(L(*pt))); at = si + 2
                    return ["wire", j, at]
        return ["open"]
    for i, w in enumerate(wires):
        w["end1"] = end_of(w["_pts"][0], i); w["end2"] = end_of(w["_pts"][-1], i)
        w["drawn"] = True                       # a person's wire: a --rewire keeps it
    # a PWR_FLAG is a wire end of its own kind: the wire stays (the +5V run to L1
    # on the flux module ended on one, and dropping it as a stub cut L1 off),
    # and the flag's place is kept per net so the writer puts its flag back there
    flags: list[dict] = []
    for w in wires:
        for k in ("end1", "end2"):
            e = w[k]
            if e[0] == "pin" and str(e[1]).startswith("#"):
                pt = w["points"][0] if k == "end1" else w["points"][-1]
                w[k] = ["flag", w["net"]]
                if not any(abs(f["x"] - pt[0]) < 1e-6 and abs(f["y"] - pt[1]) < 1e-6 for f in flags):
                    flags.append({"net": w["net"], "x": pt[0], "y": pt[1]})
    # every wire as drawn, an open end included: the replay writes it back and
    # the readback names it (a wire the person left hanging is theirs to trim)
    good = wires
    for w in wires:
        w.pop("_pts", None)
    hanging = [w for w in wires if w["end1"][0] == "open" or w["end2"][0] == "open"]
    if hanging:
        notes.append(f"{len(hanging)} wires with an open end, kept as drawn: " + ", ".join(
            f"{w['net']} at ({(w['points'][0] if w['end1'][0] == 'open' else w['points'][-1])[0]:g}, {(w['points'][0] if w['end1'][0] == 'open' else w['points'][-1])[1]:g})" for w in hanging[:4]))
    if page:
        for w in good:
            w["page"] = page
        for f in flags:
            f["page"] = page
    data["wires"] = [w for w in data.get("wires", []) if not mine(w)] + good
    data["flags"] = [f for f in data.get("flags", []) if not mine(f)] + flags
    data["pulled"] = {"sheet": sheet.name, "when": datetime.datetime.now().isoformat(timespec="seconds")}   # the next build replays this
    if page:
        data.setdefault("pulled_pages", {})[page] = dict(data["pulled"])
    # the sheet is the drawing whole: a build's own ports from before it are
    # not on it. Left in place they were drawn by every replay -- seven of
    # them on expo-single-supply from a placer run of an older circuit,
    # rail symbols and RC/VS labels on parts that no longer exist
    data["ports"] = [p for p in data.get("ports", []) if not mine(p)]
    layout_path.parent.mkdir(parents=True, exist_ok=True)
    layout_path.write_text(json.dumps(data, indent=1))
    notes.insert(0, f"{len(placements)} placements: {moved} moved, {new} new; {len(pinned)} ports pinned, {pmoved} of the {len(was)} already pinned moved; "
                    f"{len(good)} wires; frame ({ox:g}, {oy:g})")
    return notes
