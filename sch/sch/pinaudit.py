# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch rules --audit [-o DIR] [--only NAME ...] -- the library against the pin-blocks rules: a report, never a gate

The library (library/blocks) holds sealed products of every vintage and
unsigned drafts; it is not test material.
This reads it and writes nothing there: each block's
circuit is copied to DIR/fresh/NAME and built there with the working
tree's placer; the block's own sealed drawing (its build/sch/layout.json)
is read where it is. Both are held to every rule, per block, and the
report says per rule how many sealed drawings predate it:

    12 blocks predate rail-height

DIR/report.txt and DIR/report.json carry every finding; DIR defaults to a
fresh folder under the system temp directory and is printed. The
library's manifest (every file's size and time) is taken before and after
and the last line says `library untouched` -- or names what changed, and
the exit is 2. Otherwise the exit is 0 whatever the scores: an audit
informs, the curated corpus gates.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def manifest(root: Path) -> dict:
    out = {}
    for dp, _dns, fns in os.walk(root):
        for f in fns:
            p = os.path.join(dp, f)
            try:
                st = os.stat(p, follow_symlinks=False)
            except OSError:
                continue
            out[p] = (st.st_size, st.st_mtime_ns)
    return out


def corpus(library: Path) -> dict[str, Path]:
    """{block: its circuit file}: library/blocks/*/docs/NAME.txt with part and plan lines."""
    out = {}
    for f in sorted((library / "blocks").glob("*/docs/*.txt")):
        if f.stem.replace("_", "-") != f.parent.parent.name.replace("_", "-"):
            continue
        lines = f.read_text(errors="replace").splitlines()
        if any(l.startswith("part ") for l in lines) and any(l.startswith("plan ") for l in lines):
            out[f.parent.parent.name] = f
    return out


def _score(rep) -> dict:
    met, n, tiles = rep.score()
    fails = sorted({f.rule for f in rep.findings if not f.ok})
    return {"met": met, "of": n, "tiles": tiles, "fails": fails,
            "lines": [f.line() for f in rep.findings if not f.ok]}


def audit(library: Path, out: Path, only: list[str] | None = None) -> int:
    from . import blocks, circuit as cf, cli, edit, pinblocks, pinrules, route
    before = manifest(library)
    circuits = corpus(library)
    if only:
        missing = [n for n in only if n not in circuits]
        if missing:
            print(f"audit: no block called {', '.join(missing)}")
            return 1
        circuits = {n: circuits[n] for n in only}
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "fresh", ignore_errors=True)
    rows = []
    for name, src in circuits.items():
        row = {"block": name, "circuit": str(src)}
        sealed_layout = src.parent.parent / "build" / "sch" / "layout.json"
        if sealed_layout.exists():
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    row["sealed"] = _score(pinrules.check_design(src.parent.parent))
            except (Exception, SystemExit) as e:         # a drawing an older tool wrote, one with no circuit, or a circuit file `sch rules` refuses
                row["sealed"] = {"error": f"{type(e).__name__}: {e}"}
        else:
            row["sealed"] = None
        work = out / "fresh" / name / "docs"
        work.mkdir(parents=True)
        shutil.copy(src, work / src.name)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                circ = cf.load(work / src.name, lambda l, u="": cli._fetch(l, u, with_3d=False))
                lay = blocks.build(circ, pinblocks, route, cli.search, edit) if circ.blocks else cli.search(circ, pinblocks, route)
                row["fresh"] = _score(pinrules.check(lay))
                row["fresh"]["spare"] = list(getattr(lay, "spare", []))
                row["fresh"]["bare"] = list(getattr(lay, "bare", []))
        except (Exception, SystemExit) as e:
            row["fresh"] = {"error": f"{type(e).__name__}: {e}"}
        rows.append(row)
    # the report
    lines = []
    for r in rows:
        def part(tag, sc):
            if sc is None:
                return f"{tag}: none"
            if "error" in sc:
                return f"{tag}: {sc['error']}"
            s = f"{tag}: {sc['met']} of {sc['of']}"
            if sc["fails"]:
                s += " (" + ", ".join(sc["fails"]) + ")"
            if sc.get("spare"):
                s += f" spare {' '.join(sc['spare'])}"
            return s
        lines.append(f"{r['block']}: {part('sealed', r['sealed'])}; {part('fresh', r['fresh'])}")
    predate: dict = {}
    fresh_fail: dict = {}
    for r in rows:
        for rule in (r["sealed"] or {}).get("fails", []):
            predate[rule] = predate.get(rule, 0) + 1
        for rule in (r["fresh"] or {}).get("fails", []):
            fresh_fail[rule] = fresh_fail.get(rule, 0) + 1
    sealed_rows = [r for r in rows if r["sealed"] and "error" not in r["sealed"]]
    fresh_rows = [r for r in rows if r["fresh"] and "error" not in r["fresh"]]
    head = [f"audit: {len(rows)} blocks, {len(sealed_rows)} with a sealed drawing"]
    head += [f"{n} block{'s' if n != 1 else ''} predate {rule}" for rule, n in sorted(predate.items(), key=lambda kv: (-kv[1], kv[0]))]
    head.append("sealed drawings: %d of %d rules met" % (sum(r["sealed"]["met"] for r in sealed_rows), sum(r["sealed"]["of"] for r in sealed_rows)))
    head.append("fresh builds: %d of %d rules met" % (sum(r["fresh"]["met"] for r in fresh_rows), sum(r["fresh"]["of"] for r in fresh_rows))
                + (" (" + ", ".join(f"{rule} on {n}" for rule, n in sorted(fresh_fail.items(), key=lambda kv: (-kv[1], kv[0]))) + ")" if fresh_fail else ""))
    after = manifest(library)
    changed = sorted(set(before) ^ set(after)) + sorted(p for p in before if p in after and before[p] != after[p])
    tail = ["library untouched: %d files" % len(after)] if not changed else \
        [f"LIBRARY WRITTEN: {len(changed)} file(s) changed under {library}"] + [f"  {p}" for p in changed[:40]]
    text = "\n".join(lines + [""] + head + tail) + "\n"
    (out / "report.txt").write_text(text)
    (out / "report.json").write_text(json.dumps({"library": str(library), "blocks": rows, "predate": predate,
                                                 "fresh_fail": fresh_fail, "changed": changed}, indent=1))
    print(text, end="")
    print(f"report: {out / 'report.txt'}")
    return 2 if changed else 0


def main(a) -> int:
    from .card import main_library
    out = Path(a.out) if getattr(a, "out", None) else Path(tempfile.mkdtemp(prefix="sch-audit-"))
    return audit(main_library(), out, getattr(a, "only", None) or None)
