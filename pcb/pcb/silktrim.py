# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Footprint silk cut back off exposed pads, on the board only: `pcb silk
BOARD --trim`, and the first thing `pcb silk BOARD --all` does.

the author opened the dock in KiCad's 3D view (12/14): "silk overlapping
pads... tsk tsk!". Three 0603s tucked against the codec drew their
outlines across its pads (C21-C24 over U7), two more across the headphone
amp's (C27, C30 over U8), the inductor across the buck's (L1 over U3.15),
and the USB-C footprint's own outline across its shell pads (J2). The
house projects set KiCad's silk checks to ignore, so drc and fab said
nothing.

The rule (lcsc2kicad.silkclip does the geometry, the library's writer
uses the same): a stroke of a part's silk keeps CLEAR (0.1 mm, the label
placer's labels.CLEAR) off every other part's pad mask opening; the parts
sit tight on purpose, so the line is trimmed and no part moves. A part's
silk over its OWN pads is the library's fault (fix it in ~/parts, then
`pcb silk BOARD --redraw REF`); here it is cut only where it really prints
on the pad, and said as the library's. Reference labels and other silk
text are the label placer's and are not touched; filled silk is never cut
(reported). Silk over silk (two outlines crossing) is not cut: it prints,
both shapes stay readable, and no solder or assembly step cares.

`find` is the same reading without writing: `pcb drc`'s tally and
`pcb fab`'s refusal count what --trim would cut."""
from __future__ import annotations

import uuid
from pathlib import Path

from lcsc2kicad import silkclip as SC
from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump

CLEAR = SC.CLEAR
KIND = {"fp_line": "line", "fp_arc": "arc", "fp_circle": "circle", "fp_rect": "rectangle", "fp_poly": "polygon"}


def _board_mask(doc) -> float:
    setup = sx.get(doc, "setup")
    c = sx.get(setup, "pad_to_mask_clearance") if setup is not None else None
    try:
        return float(c[1]) if c is not None and len(c) > 1 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _box(pts, g=0.0):
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    return (min(xs) - g, min(ys) - g, max(xs) + g, max(ys) + g)


def _meet(a, b) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _shape_pts(n):
    """Points a silk shape passes through, its footprint's frame, for a box round it."""
    ps = SC.paths(n)
    if not ps:
        return []
    out = []
    for p in ps:
        out += [p.at(i / 8) for i in range(9)]
    return out


def _local(fp, obs):
    out = []
    for poly, reach, tag, _b in obs:
        q = SC.to_local(fp, poly)
        out.append((q, reach, tag, _box(q)))
    return out


def run(path: Path, out: Path | None = None) -> dict:
    """Every part's footprint silk read against every pad; out None reads only. Returns
    {ref: {"others": [rows], "own": [rows]}} for the parts touched, a row {kind, tags, fate, pieces},
    fate cut | gone | filled. A tag is REF.PAD (another part's) or PAD (its own)."""
    top = sx.parse(path.read_text(encoding="utf-8"))
    doc = top[0] if top else []                # a file with nothing in it has no part, and no silk on a pad
    mask = _board_mask(doc)
    fps = [n for n in doc if isinstance(n, list) and n and n[0] == "footprint"]
    pads = []                                  # (owner index, ref, pad dict)
    for i, fp in enumerate(fps):
        ref = SC.ref_of(fp)
        for p in SC.pads(fp, mask, board=True):
            pads.append((i, ref, p))
    rep: dict = {}
    changed = False
    for i, fp in enumerate(fps):
        shapes = SC.silk_shapes(fp)
        if not shapes:
            continue
        ref = SC.ref_of(fp)
        pts = [q for _j, n, _s in shapes for q in _shape_pts(n)]
        if not pts:
            continue
        reach = _box(SC.to_page(fp, pts), 1.0)
        near = [(k, r, p) for k, r, p in pads if _meet(reach, p["box"])]
        if not near:
            continue
        edits = []
        for j, n, side in shapes:
            others = [(p["poly"], p["reach"] + CLEAR, f"{r}.{p['num']}", p["box"]) for k, r, p in near if k != i and side in p["sides"]]
            own0 = [(p["poly"], p["reach"], p["num"], p["box"]) for k, r, p in near if k == i and side in p["sides"]]
            if not others and not own0:
                continue
            # what prints: another part's pad within CLEAR, or its own pad itself
            res, tags = SC.cut(n, _local(fp, others + own0), None, clear=0.0)
            if res is None or (isinstance(res, str) and not tags):
                continue
            row = {"kind": KIND[str(n[0])], "fate": res if isinstance(res, str) else None}
            if not isinstance(res, str):
                # cut back CLEAR off every pad it is near, its own included
                own = [(p["poly"], p["reach"] + CLEAR, p["num"], p["box"]) for k, r, p in near if k == i and side in p["sides"]]
                res, tags2 = SC.cut(n, _local(fp, others + own), lambda: Str(str(uuid.uuid4())), clear=0.0)
                if res is None or isinstance(res, str):
                    continue
                tags = tags | tags2
                row["fate"], row["pieces"] = ("cut" if res else "gone"), len(res)
                edits.append((j, res))
            row["tags"] = tags
            mine = {t for t in tags if "." not in t}
            theirs = tags - mine
            ent = rep.setdefault(ref, {"others": [], "own": [], "shapes": 0})
            ent["shapes"] += 1
            if theirs:
                ent["others"].append(dict(row, tags=theirs))
            if mine:
                ent["own"].append(dict(row, tags=mine))
        if out is not None:
            for j, res in sorted(edits, key=lambda e: -e[0]):
                fp[j:j + 1] = res
                changed = True
    if out is not None:
        if changed:
            out.write_text(dump(doc) + "\n", encoding="utf-8")
        elif Path(out).resolve() != Path(path).resolve():
            import shutil
            shutil.copyfile(path, out)
    return rep


def find(path: Path) -> dict:
    """What --trim would cut, nothing written."""
    return run(path, None)


def _count(rows) -> str:
    from collections import Counter
    c = Counter(r["kind"] for r in rows)
    return ", ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in sorted(c.items()))


def _pads(tags) -> str:
    import re
    key = lambda t: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t)]
    return ", ".join(sorted(tags, key=key))


def lines(rep: dict, done: bool) -> list[str]:
    """One line a part: what was (or would be) trimmed, off whose pads."""
    out = []
    verb = "trimmed" if done else "to trim"
    for ref in sorted(rep, key=lambda r: (r.rstrip("0123456789"), int(r[len(r.rstrip("0123456789")):] or 0))):
        e = rep[ref]
        cut = [r for r in e["others"] if r["fate"] in ("cut", "gone")]
        if cut:
            gone = [r for r in cut if r["fate"] == "gone"]
            out.append(f"  {ref}: {_count(cut)} {verb} off {_pads({t for r in cut for t in r['tags']})}"
                       + (f" ({len(gone)} of them wholly within the clearance, off whole)" if gone else ""))
        own = [r for r in e["own"] if r["fate"] in ("cut", "gone")]
        if own:
            out.append(f"  {ref}: {_count(own)} {verb} off its own pad(s) {_pads({t for r in own for t in r['tags']})}: "
                       f"the library draws it so; fix the footprint in ~/parts, then pcb silk BOARD --redraw {ref}")
        for r in e["others"] + e["own"]:
            if r["fate"] == "filled":
                out.append(f"  {ref}: a filled silk {r['kind']} on {_pads(r['tags'])}, not cut (filled silk never is): "
                           f"move the part or take the shape off in KiCad")
    return out


def total(rep: dict) -> int:
    """Silk shapes on a pad."""
    return sum(e["shapes"] for e in rep.values())
