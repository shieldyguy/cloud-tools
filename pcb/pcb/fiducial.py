# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Fiducials for JLC's assembly camera on a single board (a panel gets
KiKit's from `pcb panel`): KiCad's Fiducial_1mm_Mask2mm, a 1 mm copper dot
in a 2 mm mask opening, pad clearance 0.6 mm so a pour stays off the
opening. N of them, each in a different corner of the outline's box, at the
clear spot nearest that corner: off pads, tracks, vias, holes, part bodies
and front silk text by GAP, the centre EDGE in from the outline. Three take
the three corners whose clear spot is nearest; three corners of four is
never symmetric, so the camera cannot read the board turned.

Refs FID1.. past the board's highest FID, reference hidden; board_only and
out of the BOM, so parity asks the sheet for nothing and fab leaves them
out. A rerun takes off every Fiducial:... footprint and lays them again.
Tracks, vias and pour outlines are untouched; a pour's fill opens round
each dot at the next refill."""
from __future__ import annotations

import math
import re
from pathlib import Path

from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump

FOOTPRINT = ("Fiducial", "Fiducial_1mm_Mask2mm")
CORNERS = {"bl": (0, 0), "br": (1, 0), "tl": (0, 1), "tr": (1, 1)}      # pcb frame, Y up


def _copper(b, step: float = 0.25) -> list[tuple[float, float, float, float, str]]:
    """Front tracks and vias as small boxes along each run (a diagonal's
    bounding box would wall off half the board), and every part's holes."""
    out = []
    for t in b.traces:
        pts = [p for p in t.points if p[2] == 0]
        name = b.nets.get(t.net, "track")
        for (ax, ay, _l, w, _v), (bx, by, _l2, _w2, _v2) in zip(pts, pts[1:] or pts):
            n = max(1, int(math.hypot(bx - ax, by - ay) / step))
            for k in range(n + 1):
                x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
                out.append((x - w / 2, y - w / 2, x + w / 2, y + w / 2, f"{name} copper"))
    for c in b.components:
        for x, y, keep, drill in c.holes:
            r = max(keep, drill) / 2
            out.append((x - r, y - r, x + r, y + r, f"{c.ref} hole"))
    return out


def place(path: Path, out: Path, n: int = 3, edge: float = 3.0, gap: float = 1.5, step: float = 0.1) -> dict:
    """Lays N fiducials and writes OUT; returns {placed: [(ref, corner, x, y, off)], removed}.
    SystemExit, nothing written, when fewer than N corners have a clear spot."""
    import numpy as np
    from . import kicad, silk
    from .kicad import _Ids, _kicad_footprint, _prop
    if not 1 <= n <= 4:
        raise SystemExit("--n is 1 to 4: one fiducial per corner")
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    n0 = len(doc)
    doc[:] = [x for x in doc if not (isinstance(x, list) and x and x[0] == "footprint" and str(x[1]).startswith(f"{FOOTPRINT[0]}:"))]
    removed = n0 - len(doc)
    tmp = out.with_name(out.stem + ".fid-trial" + out.suffix)
    tmp.write_text(dump(doc) + "\n", encoding="utf-8")
    try:
        b = kicad.load(tmp)
        obs = silk.obstacles(tmp, b, doc=doc, skip=None, bodies=True) + _copper(b)
    finally:
        tmp.unlink(missing_ok=True)
    free, xs, ys, (x0, y0, x1, y1) = silk.free_grid(b, obs, edge, gap, step)
    X, Y = np.meshgrid(xs, ys)
    found = []
    for name, (cx, cy) in CORNERS.items():
        px, py = (x1 if cx else x0), (y1 if cy else y0)
        d = np.where(free, np.hypot(X - px, Y - py), np.inf)
        i, j = np.unravel_index(int(np.argmin(d)), d.shape)
        if np.isfinite(d[i, j]):
            found.append((float(d[i, j]), name, float(xs[j]), float(ys[i])))
    found.sort()
    if len(found) < n:
        raise SystemExit(f"fiducials refused: {n} wanted, {len(found)} corner(s) have a spot {gap:g} mm clear of everything "
                         f"and {edge:g} mm in from the edge; nothing written. Smaller --gap or --edge, or make room")
    used = [int(m.group(1)) for x in doc if isinstance(x, list) and x and x[0] == "footprint"
            for m in [re.fullmatch(r"FID(\d+)", _prop(x, "Reference") or "")] if m]
    k = max(used, default=0) + 1
    ids = _Ids(str(path) + "fiducials")
    last_fp = max(i for i, x in enumerate(doc) if isinstance(x, list) and x and x[0] == "footprint")
    fps, placed = [], []
    for off, corner, x, y in sorted(found[:n], key=lambda f: list(CORNERS).index(f[1])):
        lib = _kicad_footprint(*FOOTPRINT)
        ref = f"FID{k}"
        k += 1
        rest = []
        for node in lib[2:]:
            if not isinstance(node, list) or not node or node[0] in ("version", "generator", "generator_version", "layer"):
                continue
            if node[0] == "property" and len(node) > 2 and str(node[1]) == "Reference":
                node[2] = Str(ref)
                if sx.get(node, "hide") is None:
                    node.insert(next((i for i, c in enumerate(node) if isinstance(c, list) and c and c[0] == "effects"), len(node)), ["hide", "yes"])
            if node[0] == "attr" and "board_only" not in [str(v) for v in node[1:]]:
                node.append("board_only")
            rest.append(node)
        fps.append(["footprint", Str(f"{FOOTPRINT[0]}:{FOOTPRINT[1]}"), ["layer", Str("F.Cu")], ["uuid", ids()],
                    ["at", round(x, 3), round(-y, 3)]] + rest)
        placed.append((ref, corner, x, y, off))
    doc[last_fp + 1:last_fp + 1] = fps
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"placed": placed, "removed": removed}
