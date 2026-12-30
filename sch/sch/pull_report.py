# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What a pull prints, in this order:
  the sheet pulled and its save time;
  Changed: the circuit file before the pull against after -- parts added,
    removed or changed, each pin whose net moved, nets renamed, rule lines
    dropped with the parts they named, flag lines added or removed;
    "Nothing changed electrically." when that is so;
  Moved in the drawing: layout.json before the pull against after, in the
    sheet's own mm -- parts moved or turned, wires redrawn or straightened;
    nothing when nothing moved;
  Needs you: each problem on the sheet once, by page, with its place in
    KiCad's mm and what to do (a wire carrying two net names, a wire end
    on nothing, a label on nothing);
  Next: pcb update, when parts or pins changed and a board exists.
--verbose prints the pull's working lines first: placements, ports
pinned, wires, files written.
"""
# the working lines were not useful to a human. Changed
# is computed from both files parsed (circuit.parse), never from printed
# notes; Needs you from the reader's findings with their places
# (touching.connect's `findings`), deduplicated by what and where (needs()).
from __future__ import annotations

import re
from pathlib import Path


def _ref_key(token: str):
    m = re.match(r"([A-Za-z]*)(\d*)(.*)", token)
    return (m.group(1).upper(), int(m.group(2) or 0), m.group(3))


def _pin_key(rp: tuple[str, str]):
    ref, pin = rp
    return (_ref_key(ref), (0, int(pin), "") if pin.isdigit() else (1, 0, pin))


def snapshot(circ: Path):
    """The circuit file as parsed, or None when there is none or it does not parse."""
    from . import circuit as cf
    if not circ.is_file():
        return None
    try:
        return cf.parse(circ)
    except (ValueError, OSError):
        return None


def _parts(st) -> dict:
    """ref -> (part, value, fit): fit is "dnp", "holes" or "". A label is
    a name on the drawing, not the circuit, and is left out."""
    holes = getattr(st, "holes", None) or set()
    return {ref: (ident, value, "dnp" if ref in st.dnp else "holes" if ref in holes else "")
            for ref, ident, value, _kind, _side, _label in st.parts}


def _same_part(a, b) -> bool:
    """One part either way: the same number, and the same value or one
    left blank (a blank value is the filed part's, which a pull writes in)."""
    from . import library, values
    if a[2] != b[2]:
        return False
    if a[0].upper() != b[0].upper() and not library.same_part(a[0], b[0]):
        return False
    return not a[1] or not b[1] or a[1] == b[1] or values.same(a[1], b[1])


def _say_part(p) -> str:
    ident, value, fit = p
    return " ".join(x for x in (value, f"({ident})", fit) if x)


def _pins(st, pin_map: dict) -> dict:
    """(ref, pin number) -> net, pin names resolved through the sheet's symbols."""
    from .sync import _resolve
    out = {}
    for name, toks in st.nets:
        for tok in toks:
            ref, _, pin = tok.partition(".")
            if pin:
                out[(ref, _resolve(pin_map, ref, pin))] = name
    return out


def changed(before, after, pin_map: dict) -> tuple[list[str], bool]:
    """The Changed lines and whether any is electrical (a part or a pin):
    a flag line alone does not put the board behind."""
    if after is None:
        return ["The circuit file did not parse after the pull: sch check it."], False
    if before is None:
        return [f"New circuit file: {len(after.parts)} parts, {len(after.nets)} nets."], True
    out: list[str] = []
    pb, pa = _parts(before), _parts(after)
    gone = sorted(set(pb) - set(pa), key=_ref_key)
    new = sorted(set(pa) - set(pb), key=_ref_key)
    nb, na = _pins(before, pin_map), _pins(after, pin_map)
    for ref in gone:
        out.append(f"{ref}  removed: {_say_part(pb[ref])}")
    for ref in new:
        on = sorted(((r, p), n) for (r, p), n in na.items() if r == ref)
        on.sort(key=lambda x: _pin_key(x[0]))
        wired = ", ".join(f"{p} on {n}" for (_, p), n in on[:8]) + (f", {len(on) - 8} more" if len(on) > 8 else "")
        out.append(f"{ref}  added: {_say_part(pa[ref])}" + (f"; {wired}" if wired else ""))
    for ref in sorted(set(pa) & set(pb), key=_ref_key):
        if not _same_part(pa[ref], pb[ref]):
            out.append(f"{ref}  now {_say_part(pa[ref])} (was {_say_part(pb[ref])})")
    # renames: a net whose pins (less the parts that came or went) are all
    # another name's now, the old name gone and the new one new
    old_sets: dict[str, frozenset] = {}
    for rp, n in nb.items():
        if rp[0] not in gone:
            old_sets.setdefault(n, set()).add(rp)
    new_sets: dict[str, frozenset] = {}
    for rp, n in na.items():
        if rp[0] not in new:
            new_sets.setdefault(n, set()).add(rp)
    by_set = {frozenset(s): n for n, s in new_sets.items() if n not in old_sets}
    renamed = {}
    for n, s in old_sets.items():
        if n not in new_sets and s and frozenset(s) in by_set:
            renamed[n] = by_set[frozenset(s)]
    for o, n in sorted(renamed.items()):
        out.append(f"net {o}  renamed {n}")
    moved = []
    for rp in sorted(set(nb) | set(na), key=_pin_key):
        if rp[0] in gone or rp[0] in new:
            continue
        was = renamed.get(nb.get(rp), nb.get(rp))
        now = na.get(rp)
        if was != now:
            moved.append(f"{rp[0]}.{rp[1]}  now on {now or 'nothing'} (was {was or 'nothing'})")
    out += moved
    electrical = bool(out)
    # rule lines: a pull only trims or drops them, for parts or nets that left
    rb = [r.text() for r in before.rules]
    ra = [r.text() for r in after.rules]
    left = list(ra)
    lost = []
    for t in rb:
        if t in left:
            left.remove(t)
        else:
            lost.append(t)
    trimmed: dict[str, int] = {}
    for t in left:                                 # after-only: a line that lost a name
        v = t.split()[0]
        trimmed[v] = trimmed.get(v, 0) + 1
    dropped: dict[str, list[str]] = {}
    for t in lost:
        dropped.setdefault(t.split()[0], []).append(t)
    for v, ts in sorted(dropped.items()):
        k = len(ts) - trimmed.get(v, 0)
        if k <= 0:
            continue
        only = all(any(re.split(r"[.\s]", w)[0] in gone for w in t.split()[1:]) for t in ts) and gone
        out.append(f"dropped {k} {v} line{'s' if k > 1 else ''} that only named "
                   + ("the removed parts" if only else "parts or nets the sheet no longer has"))
    for v, k in sorted(trimmed.items()):
        out.append(f"{k} {v} line{'s' if k > 1 else ''} lost the removed parts and kept the rest")
    # flag lines
    fb = {n: (d, c) for n, d, c in before.terminals}
    fa = {n: (d, c) for n, d, c in after.terminals}
    say = lambda dc: " ".join(x for x in (dc[0], f'"{dc[1]}"' if dc[1] else "") if x) or "no direction"
    for n in sorted(set(fa) - set(fb)):
        out.append(f"flag {n}  added: {say(fa[n])}")
    for n in sorted(set(fb) - set(fa)):
        out.append(f"flag {n}  removed")
    for n in sorted(set(fa) & set(fb)):
        if fa[n] != fb[n]:
            out.append(f"flag {n}  now {say(fa[n])} (was {say(fb[n])})")
    return out, electrical


def _at(pt) -> str:
    """A scene point (y up) as KiCad shows it on the page (y down), mm."""
    return f"({pt[0]:g}, {-pt[1] + 0.0:g})"


def needs(findings: list[dict], flag_notes: list[str] = (), extra: list[str] = ()) -> list[str]:
    """One line per physical problem, grouped by page. Deduplicated by
    what the problem is and where: a short by its names and the labels
    on the wire, an open end or a stray label by its point."""
    seen = set()
    by_page: dict = {}
    for f in findings:
        page = f.get("page")
        k = f["kind"]
        if k == "short":
            losers = sorted({(n, (round(p[0], 2), round(p[1], 2))) for n, p in f["labels"]})
            key = (page, k, tuple(f["names"]), tuple(losers))
            names = " and ".join(f["names"])
            if len(losers) == 1:
                n, at = losers[0]
                line = (f"the wire under the {n} label at {_at(at)} carries {names}. The circuit file "
                        f"kept {f['kept']}: delete that {n} label, or cut the wire if they are two nets.")
            else:
                where = ", ".join(f"the {n} label at {_at(at)}" for n, at in losers[:4]) or "the other labels"
                line = (f"one wire carries {names}. The circuit file kept {f['kept']}: "
                        f"delete {where}, or cut the wire if they are two nets.")
        elif k == "open":
            key = (page, k, round(f["pt"][0], 2), round(f["pt"][1], 2))
            line = f"a {f['net'] + ' ' if f['net'] else ''}wire ends on nothing at {_at(f['pt'])}: run it to its pin or delete the stub."
        elif k == "label":
            key = (page, k, f["name"], round(f["pt"][0], 2), round(f["pt"][1], 2))
            line = f"the {f['name']} label at {_at(f['pt'])} sits on nothing: put it on its wire or delete it."
        elif k == "collide":
            key = (page, k, tuple(f["pins"]))
            pins = ", ".join(f"{r}.{p}" for r, p in f["pins"][:4])
            line = (f"the unlabelled net on {pins} is called {f['name']}, since {f['kept']} names another net: "
                    f"label it.")
        else:
            continue
        if key in seen:
            continue
        seen.add(key)
        by_page.setdefault(page, []).append(line)
    for n in flag_notes:
        page, _, rest = n.partition(": ") if re.match(r"^[A-Za-z0-9_-]+: flag ", n) else (None, "", n)
        by_page.setdefault(page or None, []).append(rest.replace("left as the circuit file has it", "make them agree"))
    for n in extra:
        by_page.setdefault(None, []).append(n)
    out = []
    for page, lines in by_page.items():
        if page is None:
            out += lines
        else:
            out.append(f"{page} sheet:")   # "mcu sheet", not "mcu": a reader asked whether it meant the board
            out += [f"  {l}" for l in lines]
    return out


def _sheet_xy(data: dict):
    """layout mm -> the sheet's mm: KiCad's frame (kicad_pull._frame's
    `kicad_frame`, x on, y down from its origin); a sheet without one is
    printed in layout mm."""
    kf = data.get("kicad_frame")
    if kf:
        ox, oy = float(kf[0]), float(kf[1])
        return lambda x, y: (round(x + ox, 2), round(oy - y, 2))
    return lambda x, y: (round(x, 2), round(y, 2))


def _runs(polylines) -> set:
    """A net's copper as maximal straight runs: ('v', x, y0, y1) and
    ('h', y, x0, x1), overlapping and touching pieces joined; a slanted
    piece kept as it is. Where the joints fall is not in it."""
    lines: dict = {}
    other = set()
    for pts in polylines:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            x1, y1, x2, y2 = (round(v, 3) for v in (x1, y1, x2, y2))
            if x1 == x2 and y1 != y2:
                lines.setdefault(("v", x1), []).append((min(y1, y2), max(y1, y2)))
            elif y1 == y2 and x1 != x2:
                lines.setdefault(("h", y1), []).append((min(x1, x2), max(x1, x2)))
            elif (x1, y1) != (x2, y2):
                other.add(("s", x1, y1, x2, y2) if (x1, y1) < (x2, y2) else ("s", x2, y2, x1, y1))
    out = set(other)
    for (k, c), spans in lines.items():
        spans.sort()
        lo, hi = spans[0]
        for a, b in spans[1:]:
            if a <= hi + 1e-6:
                hi = max(hi, b)
            else:
                out.add((k, c, lo, hi)); lo, hi = a, b
        out.add((k, c, lo, hi))
    return out


def _mm(pt) -> str:
    """A point already in the sheet's mm (_sheet_xy), as KiCad shows it."""
    return f"({pt[0]:g}, {pt[1] + 0.0:g})"


def _shifted(before: dict, after: dict) -> dict:
    """`before` moved by the offset most of its parts share with `after`.
    A layout.json rebuilt since the sheet was written holds the same
    drawing somewhere else on the page: on svf3 every part sat
    109.22, -31.75 mm from the open window's, and a live pull called every
    net's wire redrawn. A whole drawing in one place is not a move."""
    pb, pa = before.get("placements") or {}, after.get("placements") or {}
    votes: dict = {}
    for ref in set(pb) & set(pa):
        k = (round(pa[ref]["x"] - pb[ref]["x"], 2), round(pa[ref]["y"] - pb[ref]["y"], 2))
        votes[k] = votes.get(k, 0) + 1
    if not votes:
        return before
    (dx, dy), n = max(votes.items(), key=lambda kv: kv[1])
    if (dx, dy) == (0.0, 0.0) or 2 * n <= len(set(pb) & set(pa)):
        return before
    out = dict(before)
    out["placements"] = {r: {**p, "x": p["x"] + dx, "y": p["y"] + dy} for r, p in pb.items()}
    out["wires"] = [{**w, "points": [[x + dx, y + dy] for x, y in w.get("points") or []]} for w in before.get("wires") or []]
    return out


def _turn(a: dict, b: dict) -> bool:
    import math
    da = (float(a.get("angle", 0)) - float(b.get("angle", 0))) % (2 * math.pi)       # -pi/2 is 3pi/2
    return min(da, 2 * math.pi - da) > 1e-3 or bool(a.get("hflip")) != bool(b.get("hflip"))


def moves(before: dict, after: dict) -> dict:
    """{"parts": refs moved or turned, "nets": nets whose wires were
    redrawn}, the record the replay after a pull reads to tell a tile it
    moved nothing in from one it did. A flag that moved counts as its
    part's move. A run split at a new joint is not a redraw: KiCad's
    resave split the CS wire at a junction on thermo's TC tile and nothing
    else changed."""
    before = _shifted(before, after)
    pb, pa = before.get("placements") or {}, after.get("placements") or {}
    parts = {r for r in set(pb) & set(pa)
             if abs(pb[r]["x"] - pa[r]["x"]) > 0.01 or abs(pb[r]["y"] - pa[r]["y"]) > 0.01 or _turn(pb[r], pa[r])}
    parts |= set(pb) ^ set(pa)
    fb = {(tuple(f.get("pin") or ()), f.get("net")): f for f in before.get("pinned_ports") or []}
    fa = {(tuple(f.get("pin") or ()), f.get("net")): f for f in after.get("pinned_ports") or []}
    for k in set(fb) | set(fa):
        a, b = fb.get(k), fa.get(k)
        if (a is None or b is None or abs(a.get("x", 0) - b.get("x", 0)) > 0.01
                or abs(a.get("y", 0) - b.get("y", 0)) > 0.01 or _turn(a, b)) and k[0]:
            parts.add(k[0][0])

    def by_net(data):
        nets: dict = {}
        for w in data.get("wires") or []:
            nets.setdefault(w.get("net", ""), []).append(w)
        return nets
    pts = lambda ws: [[tuple(p) for p in w.get("points") or []] for w in ws]
    wb, wa = by_net(before), by_net(after)
    wired, nets = set(), set()
    for n in set(wb) | set(wa):
        diff = _runs(pts(wb.get(n, []))) ^ _runs(pts(wa.get(n, [])))
        if not diff:
            continue
        # the parts at the ends of the wires that lie on a redrawn run; a
        # redrawn wire with no part at either end leaves the net unplaced
        ends = {e[1] for w in wb.get(n, []) + wa.get(n, []) if _runs(pts([w])) & diff or _on(_runs(pts([w])), diff)
                for e in (w.get("end1"), w.get("end2")) if isinstance(e, list) and len(e) > 1 and e[0] in ("pin", "port")}
        if ends:
            wired |= ends
        else:
            nets.add(n)
    return {"parts": sorted(parts, key=_ref_key), "wired": sorted(wired, key=_ref_key), "nets": sorted(nets)}


def _on(pieces: set, runs: set) -> bool:
    """Any piece lying along one of `runs`."""
    for p in pieces:
        for r in runs:
            if p[0] == r[0] and p[0] in ("v", "h") and abs(p[1] - r[1]) < 1e-3 and p[2] < r[3] - 1e-3 and r[2] < p[3] - 1e-3:
                return True
    return False


def drawing(before: dict, after: dict) -> list[str]:
    """What moved in the drawing when the nets are the same: parts moved or
    turned, and per net its wires redrawn or straightened, in the sheet's
    mm. A wire nudged on a sheet made the pull say only
    "Nothing changed electrically": true, and the edit was nowhere in it
    was read. Empty when nothing moved."""
    xy = _sheet_xy(after if after.get("kicad_frame") else before)
    out = []
    before = _shifted(before, after)
    pb, pa = before.get("placements") or {}, after.get("placements") or {}
    for ref in sorted(set(pb) & set(pa), key=_ref_key):
        a, b = pb[ref], pa[ref]
        moved = abs(a["x"] - b["x"]) > 0.01 or abs(a["y"] - b["y"]) > 0.01
        import math
        da = (float(a.get("angle", 0)) - float(b.get("angle", 0))) % (2 * math.pi)       # -pi/2 is 3pi/2
        turned = min(da, 2 * math.pi - da) > 1e-3 or bool(a.get("hflip")) != bool(b.get("hflip"))
        if moved:
            out.append(f"{ref} moved from {_mm(xy(a['x'], a['y']))} to {_mm(xy(b['x'], b['y']))}" + (", turned" if turned else ""))
        elif turned:
            out.append(f"{ref} turned at {_mm(xy(b['x'], b['y']))}")

    def by_net(data):
        nets: dict = {}
        for w in data.get("wires") or []:
            nets.setdefault(w.get("net", ""), []).append([tuple(p) for p in w.get("points") or []])
        return nets
    wb, wa = by_net(before), by_net(after)
    for net in sorted(set(wb) | set(wa)):
        rb, ra = _runs(wb.get(net, [])), _runs(wa.get(net, []))
        if rb == ra:
            # a point inside one straight run that the wires had and do not
            # (a joint gone: straightened), or have and did not (a joint added)
            pts = lambda ws: {(round(p[0], 3), round(p[1], 3)) for w in ws for p in w}
            was, now = pts(wb.get(net, [])), pts(wa.get(net, []))
            for (x, y), said in sorted([(p, "gone") for p in was - now] + [(p, "added") for p in now - was]):
                run = next((r for r in ra if r[0] == "v" and abs(r[1] - x) < 1e-3 and r[2] + 1e-3 < y < r[3] - 1e-3), None) \
                    or next((r for r in ra if r[0] == "h" and abs(r[1] - y) < 1e-3 and r[2] + 1e-3 < x < r[3] - 1e-3), None)
                if run is None:
                    continue
                if run[0] == "v":
                    (sx, s0), (_x, s1), (_jx, j) = xy(x, run[2]), xy(x, run[3]), xy(x, y)
                    where, along = f"x {sx:g}", "y"
                else:
                    (s0, sy), (s1, _y), (j, _jy) = xy(run[2], y), xy(run[3], y), xy(x, y)
                    where, along = f"y {sy:g}", "x"
                lo, hi = sorted((s0, s1))
                out.append(f"{net}: the run at {where} from {along} {lo:g} to {hi:g} "
                           + (f"straightened, its joint at {along} {j:g} gone" if said == "gone" else f"took a joint at {along} {j:g}"))
            continue
        diff = rb ^ ra
        pts = [xy(r[1], v) if r[0] == "v" else xy(v, r[1]) if r[0] == "h" else xy(*r[1:3])
               for r in diff for v in ((r[2], r[3]) if r[0] in ("v", "h") else (0,))]
        if r_pts := [p for p in pts]:
            xs, ys = [p[0] for p in r_pts], [p[1] for p in r_pts]
            out.append(f"{net}: wire redrawn between {_mm((min(xs), min(ys)))} and {_mm((max(xs), max(ys)))}")
    return out


def render(header: str, changed_lines: list[str], need_lines: list[str], next_line: str = "",
           drawn_lines: list[str] = ()) -> str:
    out = [header, "", "Changed:"]
    out += [f"  {l}" for l in changed_lines] if changed_lines else ["  Nothing changed electrically."]
    if drawn_lines:
        out += ["", "Moved in the drawing:"] + [f"  {l}" for l in drawn_lines]
    if need_lines:
        out += ["", "Needs you:"] + [f"  {l}" for l in need_lines]
    if next_line:
        out += ["", f"Next: {next_line}"]
    return "\n".join(out)


def header(name: str, sheets: list[Path]) -> str:
    import datetime
    when = max((s.stat().st_mtime for s in sheets if s.exists()), default=None)
    at = datetime.datetime.fromtimestamp(when).strftime("%H:%M") if when else "?"
    if len(sheets) > 1:
        return f"Pulled the {name} sheets, {len(sheets) - 1} pages (saved {at})."
    return f"Pulled the {name} sheet (saved {at})."
