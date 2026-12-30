# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Who drew each block of a layout, and when: layout.json's `drawn`.

One record per block, and per part in no block (keyed by its ref):

    by     pin-blocks | orbit | pull | paste:LIBRARY-BLOCK | edit | add | kept
    how    build | fresh | rebuild | pull | paste | edit | add | kept
    when   the time the record was written (None on a `kept` backfill)
    sch    short hash of the sch commit that ran, "working tree" when
           sch/sch had uncommitted changes
    moves  edit and gather commands on its parts since it was placed

A plain build leaves the record of a block it kept alone and writes one
only for a block it placed whole. A block a build keeps with no record
(drawn before records) is backfilled with how=kept and no time: by is
paste:NAME when every part is adopted from one library block's sheet,
pull when the layout is pulled, kept otherwise.
"""
from __future__ import annotations

import json
import math
import subprocess
from datetime import datetime
from pathlib import Path

_SCH = Path(__file__).resolve().parent
_VERSION: str | None = None


def version() -> str:
    """The sch that is running: HEAD's short hash, or "working tree"."""
    global _VERSION
    if _VERSION is None:
        try:
            h = subprocess.run(["git", "-C", str(_SCH), "rev-parse", "--short=8", "HEAD"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
            dirty = subprocess.run(["git", "-C", str(_SCH), "status", "--porcelain", "--", "."],
                                   capture_output=True, text=True, timeout=5).stdout.strip()
            _VERSION = "working tree" if dirty else (h or "unknown")
        except (OSError, subprocess.SubprocessError):
            _VERSION = "unknown"
    return _VERSION


def record(by: str, how: str, moves: int = 0) -> dict:
    return {"by": by, "how": how, "when": datetime.now().isoformat(timespec="seconds"),
            "sch": version(), "moves": moves}


def unit_of(blocks: dict, refs) -> dict:
    """ref -> its block's name, or the ref itself for a part in no block."""
    home = {r: name for name, members in (blocks or {}).items() for r in members}
    return {r: home.get(r, r) for r in refs}


def _backfill(unit: str, members: list, data: dict) -> dict:
    sheets = {(data.get("adopted") or {}).get(r, {}).get("sheet") for r in members}
    by = "kept"
    if len(sheets) == 1 and None not in sheets:
        parts = Path(next(iter(sheets))).parts
        for i in range(len(parts) - 2):
            if parts[i] == "library" and parts[i + 1] == "blocks":
                by = f"paste:{parts[i + 2]}"
    if by == "kept" and data.get("pulled"):
        by = "pull"
    return {"by": by, "how": "kept", "when": None, "sch": None, "moves": 0}


def after_build(old: dict | None, blocks: dict, refs, kept: set, by: str, how: str,
                rebuilt: str | None = None) -> dict:
    """The records a build leaves. `old` is the kept layout.json's data (None
    for a first or --fresh build), `kept` the refs whose placement it kept."""
    old = old or {}
    was = old.get("drawn") or {}
    members: dict[str, list] = {}
    for r, u in unit_of(blocks, refs).items():
        members.setdefault(u, []).append(r)
    rebuilt_set = ({x for x in rebuilt.split(",") if x} if isinstance(rebuilt, str)
                   else set(rebuilt or ()))
    out = {}
    for u, rs in members.items():
        if any(r in kept for r in rs):
            out[u] = was.get(u) or _backfill(u, rs, old)
        else:
            out[u] = record(by, "rebuild" if u in rebuilt_set else how)
    return out


def mark(data: dict, refs, by: str, how: str) -> list[str]:
    """A new record for every unit holding one of `refs`; the units named."""
    blocks = data.get("blocks") or {}
    units = sorted(set(unit_of(blocks, refs).values()))
    live = set(unit_of(blocks, data.get("placements") or {}).values())
    d = {u: r for u, r in (data.get("drawn") or {}).items() if u in live}
    for u in units:
        d[u] = record(by, how)
    data["drawn"] = d
    return units


def bump(drawn: dict, blocks: dict, refs, by: str = "edit") -> None:
    """One more move on every unit holding one of `refs` (one command)."""
    for u in set(unit_of(blocks, refs).values()):
        if u in drawn:
            drawn[u] = {**drawn[u], "moves": int(drawn[u].get("moves") or 0) + 1}
        else:
            drawn[u] = record(by, by, moves=1)


def snapshot(placements: dict) -> dict:
    return {r: (round(p.x, 3), round(p.y, 3), round(math.degrees(p.angle)) % 360, bool(p.hflip)) for r, p in placements.items()}


def moved_refs(before: dict, placements: dict) -> list[str]:
    """Refs whose placement is not what `snapshot` took."""
    now = snapshot(placements)
    return [r for r, k in now.items() if before.get(r) != k]


def rows(data: dict) -> list[dict]:
    blocks = data.get("blocks") or {}
    return [{"unit": u, "block": u in blocks, **rec} for u, rec in sorted((data.get("drawn") or {}).items())]


def line(row: dict) -> str:
    """drawn  block-SVF       pin-blocks  fresh  2026-10-20 19:05  sch 76ab30d3  moves 3"""
    name = f"block-{row['unit']}" if row.get("block") else row["unit"]
    by, how = row.get("by") or "?", row.get("how") or ""
    bits = [f"drawn  {name:14}", by]
    if how and how != by.split(":")[0]:
        bits.append(how)
    w = row.get("when")
    bits.append(w.replace("T", " ")[:16] if w else "before records")
    if row.get("sch"):
        bits.append(f"sch {row['sch']}")
    if row.get("moves"):
        bits.append(f"moves {row['moves']}")
    return "  ".join(bits)


def read(layout: Path) -> dict:
    try:
        return json.loads(layout.read_text()) if layout.exists() else {}
    except (OSError, ValueError):
        return {}


# --- draw lines the drawing honours ---------------------------------------
#
# layout.json's `draw_lines`: the circuit file's draw lines this drawing was
# made under. `sch rebuild --block` redraws only the parts of a line not in
# it. Before the record a rebuild for one new line dropped the parts of every
# draw line in the block: thermo's R2/D1 line took C1, F1 and D2 with it, and
# the USB corner was drawn again (run 2).

def draw_key(rule) -> str:
    """A draw line as written, refs and pins in order: 'R2 D1 series-hang U1.23'."""
    refs = [f"{r}.{p}" if p else r for r, p in rule.refs]
    return " ".join(refs[:rule.parts] + [rule.name] + refs[rule.parts:])


def draw_rules(circuit) -> list:
    return [r for r in (getattr(circuit, "rules", None) or []) if getattr(r, "verb", "") == "draw"]


def draw_lines_after_build(old: dict | None, circuit, kept: set) -> list[str]:
    """The record a build leaves: a line already recorded, or one whose
    parts this build placed (none kept). A layout from before the record
    holds every line whose parts it kept: its drawing is taken as made
    under them."""
    was = (old or {}).get("draw_lines")
    out = []
    for r in draw_rules(circuit):
        k, parts = draw_key(r), {x for x, _p in r.refs[:r.parts]}
        if (was is not None and k in was) or not (parts & kept) or (was is None and parts <= kept):
            out.append(k)
    return out


def new_draw_rules(data: dict, circuit, refs: set) -> tuple[list, bool]:
    """The draw lines naming parts in `refs` that the drawing does not yet
    honour, and whether that came from the record. With no record (a layout
    from an older run) the last such line in the file is taken as the new one."""
    mine = [r for r in draw_rules(circuit) if any(x in refs for x, _p in r.refs[:r.parts])]
    was = data.get("draw_lines")
    if was is None:
        return mine[-1:], False
    # nothing new: the rebuild redraws every draw line's parts, as it did
    return [r for r in mine if draw_key(r) not in was] or mine, True
