# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Where a design stands, read from its files.

    sch status DESIGN            the gate per tile, then the stages, who drew each block, each target, what is open, the next command
    sch status DESIGN --json     the same as one object; a page or a dashboard reads this
    sch status --all [--json]    every design in ~/tools/designs, one line each

Derived on every call from the design folder. A written ledger would be
a second truth the files could contradict, and the rule for `status` is
from the files, never from anyone's summary.

A part the circuit's stated current runs past its junction limit (`sch
heat`) is an open line from the circuit on, and its turn is the next
command until the circuit changes.

Stages in order: circuit, sim (when the plan asks a question: a sentence
ending in ?; in a library block, also when its bench exists),
sheet, review, board, placement (the layout agent's signature), routed,
copper (signed), outputs, fab (pcb fab's set, as new as the board). Each is done or not, with `when`
(the file's mtime) and one line of detail. `stage` is the last stage
done with every earlier one done.

Targets are equally live: `targets` has one entry per
target with any file, each with its sheet (promoted or not, and whether
it was saved after the build) and its board (parts, nets, traces). The
board and routed stages are done when any target's board is; a board
is routed when every multi-pad net is joined (`pcb nets`' reading), not when a trace exists. `open` is
what stands in the way, each with `what` and `do`; `next` is the one
command that moves the design.

`kind` is block for a folder under library/blocks (or examples/pin-shapes),
read off the folder's place; a block drafted anywhere else reads as a
design until its folder lands there, and status says so in a `note`.

`drawn` is one line per block (and per part in no block), from
layout.json's `drawn` record: who placed it (pin-blocks, orbit, pull,
paste:LIBRARY-BLOCK, edit, add, kept), how (build, fresh, rebuild),
when, the sch commit that ran, and the edit commands on it since:

    drawn  block-SVF       paste:svf-bjt-3v3  2026-10-20 19:05  sch 76ab30d3  moves 3
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from . import review

from .project import TARGETS

ORDER = ("circuit", "sim", "sheet", "review", "board", "placement", "routed", "copper", "outputs", "fab")


def _when(p: Path | None) -> str | None:
    return datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if p and p.exists() else None


def _mtime(p: Path) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


def _circuit_facts(path: Path) -> tuple[int, int, int, bool]:
    parts = blocks = 0; nets = set(); plan = False
    for line in path.read_text(errors="replace").splitlines():
        w = line.split()
        if not w:
            continue
        if w[0] == "part": parts += 1
        elif w[0] == "net" and len(w) > 1: nets.add(w[1])
        elif w[0] == "block": blocks += 1
        elif w[0] == "plan": plan = True
    return parts, len(nets), blocks, plan


def _unparsed(pj) -> str | None:
    """Why the design's circuit file does not parse, or None."""
    if not pj.circuit.is_file():
        return None
    from .circuit import parse
    try:
        parse(pj.circuit)
    except ValueError as e:
        return str(e).replace(str(pj.circuit), pj.circuit.name)
    return None


def _questions(path: Path) -> list[str]:
    """The plan's questions for the sim (circuit.questions)."""
    from .circuit import questions, split_comment
    plan = [split_comment(l)[0].strip()[4:].strip() for l in path.read_text(errors="replace").splitlines()
            if split_comment(l)[0].strip().split()[:1] == ["plan"]]
    return questions(" ".join(plan))


def _library_block(pj) -> bool:
    return pj.root.parent.name == "blocks" and pj.root.parent.parent.name == "library"


def _built_not_pulled(pj) -> bool:
    """A drawing a build wrote and no pull has read back: `sch paste` refuses it."""
    try:
        d = json.loads(pj.layout.read_text())
    except (OSError, ValueError):
        return False
    return bool(d.get("placements")) and not d.get("pulled")


def _score(report: Path) -> str | None:
    if not report.exists():
        return None
    for line in reversed(report.read_text(errors="replace").splitlines()):
        if line.startswith("score:"):
            return re.sub(r"\s+", " ", line[6:]).strip()
    return None


def _tilde(p) -> str:
    # absolute first: `sch status .` in the folder and `--all` from anywhere
    # print one next: line, not `sch pins .` beside `sch pins ~/...`
    s = os.path.abspath(os.path.expanduser(str(p))); h = os.path.expanduser("~")
    return "~" + s[len(h):] if s.startswith(h) else s


def _rel(pj, p: Path) -> str:
    return str(p.relative_to(pj.root)) if p.is_relative_to(pj.root) else str(p)


def _open(what: str, do: str) -> dict:
    return {"what": what, "do": do}


def _fails(report: Path) -> list[str]:
    if not report.exists():
        return []
    return [l.strip() for l in report.read_text(errors="replace").splitlines() if l.startswith("FAIL")]


def _dropped(report: Path) -> list[str]:
    """What the last build's keep dropped. Not a FAIL -- a real netlist change
    drops records too -- but not something a terminal should be allowed to
    swallow either: a hand-renamed net looks exactly like this, and the pin it
    left bare is found later, by eye, on the sheet."""
    if not report.exists():
        return []
    return [l.strip() for l in report.read_text(errors="replace").splitlines() if l.startswith("keep:")]


def _board_facts(path: Path) -> dict | None:
    """Parts, nets, traces from the board file, through pcb's reader when
    it is installed beside sch; None when it is not."""
    try:
        import pcb.board  # noqa: F401  (pcb installed beside sch)
    except ImportError:
        return None
    try:
        if path.suffix == ".kicad_pcb":
            from pcb import kicad as pk
            b = pk.load(path)
        else:
            return {"unread": True}
    except Exception as e:                       # a board we cannot read is still a board
        return {"error": str(e).splitlines()[0][:80]}
    out = {"parts": len(b.components), "nets": len(b.nets), "bottom": sum(1 for c in b.components if c.side == "Bottom"),
           "traces": sum(1 for t in b.traces if len(t.points) > 1), "outline": bool(b.outline)}
    out.update(_signatures(path, b))
    if out["traces"] and path.suffix == ".kicad_pcb":
        out.update(_connected(path))
    return out


def _connected(path: Path) -> dict:
    """{"routable": multi-pad nets, "apart": those whose pads the copper
    does not yet join}, by pcb.netcheck (pours as filled, unioning
    overlapping same-net pours). A board is routed when every net is, not
    when a wire exists: tuck's one LED wire read "done routed" on thermo.
    {} when the reader is not there."""
    try:
        from pcb import netcheck
        m = netcheck.check(path)
    except (ImportError, SystemExit, Exception):
        return {}
    nets = {n: v for n, v in m.items() if not n.startswith("__") and v.get("verdict") != "single"}
    return {"routable": len(nets), "apart": sorted(n for n, v in nets.items() if v.get("verdict") != "complete")}


def _signatures(path: Path, b) -> dict:
    """The layout agent's two answers on this board, read as pcb reads them
    (pcb/review.py): {"placement": {state, detail, round}, "copper": ...}.
    Status said "seeded, tucked" and sent a signed, routed board back to
    tuck because it never read build/pcb/review.txt (svf)."""
    try:
        from pcb import review as prv
    except ImportError:
        return {}
    out = {}
    for kind, key in (("board", "placement"), ("copper", "copper")):
        try:
            st, why = prv.state(path, b, kind)
            e = prv.parse(prv.review_path(path), kind)
        except Exception as ex:                  # a reader that fails says so; it never stops status
            st, why, e = "unread", (str(ex).splitlines() or [type(ex).__name__])[0][:80], {}
        rnd = str(e.get("round") or "0")
        out[key] = {"state": st, "detail": why, "round": int(rnd) if rnd.isdigit() else 0}
        if kind == "board":
            # a no names up to three moves: the first as it was, the rest labelled after it
            more = [f"move {i}: {m}" for i, m in enumerate(e.get("more") or [], 2)]
            out[key]["move"] = "; ".join([e.get("move", "")] + more) if st == "open" else ""
    return out


# the pcb verbs that move parts; each keeps build/pcb/BOARD.before-VERB.* when it runs
PLACERS = ("tuck", "propose", "put", "move", "stamp", "live")


def _placed_by(work_pcb: Path, name: str) -> list[str]:
    """The placing verbs that shaped the board as it stands, oldest first:
    each one's before-copy is newer than the last `pcb back`, which may have
    undone the ones before it. The svf board was tucked, put back, and
    placed by `put`; status called it "tucked"."""
    def when(verb):
        return max((_mtime(h) for h in work_pcb.glob(f"{name}.before-{verb}.*")), default=0.0)
    back = when("back")
    ran = [(when(v), v) for v in PLACERS if when(v) > back]
    return [v for _, v in sorted(ran)]


def _fab_set(root: Path, board: Path) -> dict | None:
    """pcb fab's upload set beside the design: the gerber zip, the BOM and
    the CPL, and whether it is as new as the board."""
    fab = root / "fab"
    zips = sorted(fab.glob("*_gerbers.zip")) if fab.is_dir() else []
    if not zips:
        return None
    z = max(zips, key=_mtime)
    stem = z.name[:-len("_gerbers.zip")]
    have = [f for f in (z, fab / f"{stem}_bom.csv", fab / f"{stem}_cpl.csv") if f.exists()]
    return {"files": [str(f.relative_to(root)) for f in have], "when": _when(z), "complete": len(have) == 3,
            "current": _mtime(z) + 60 >= _mtime(board)}


def _staged(pj, target: str) -> Path | None:
    from .project import SHEET_SUFFIX
    f = pj.work / f"{pj.name}{SHEET_SUFFIX[target]}"
    return f if f.exists() else None


def targets(pj, built_at: float) -> tuple[list[dict], list[dict]]:
    """One entry per target with a sheet or a board, and its open items."""
    out, open_ = [], []
    for t in TARGETS:
        sheet, board = pj.sheet(t), pj.board(t)
        if not sheet.exists() and not board.exists():
            continue
        entry: dict = {"name": t}
        if sheet.exists():
            staged = _staged(pj, t)
            saved_after = built_at > 0 and _mtime(sheet) > max(built_at, _mtime(staged) if staged else 0) + 60
            older = staged is not None and _mtime(staged) > _mtime(sheet) + 60
            entry["sheet"] = {"file": _rel(pj, sheet), "when": _when(sheet), "saved_after_build": saved_after,
                              "older_than_build": older, "at_root": sheet.parent == pj.root}
            if saved_after:
                open_.append(_open(f"{sheet.name} was saved after the build", f"sch pull {_rel(pj, sheet)}: the edits come back into the layout"))
            if older:
                open_.append(_open(f"{t}: the staged build is newer than {sheet.name}", f"{review.call(pj.root)}, then sch build docs/{pj.name}.txt --for {t}"))
        elif _staged(pj, t) is not None:
            entry["sheet"] = {"file": None, "when": None, "staged": _rel(pj, _staged(pj, t))}
        if board.exists():
            facts = _board_facts(board)
            b = {"file": _rel(pj, board), "when": _when(board), "at_root": board.parent == pj.root}
            if facts and "error" not in facts and "unread" not in facts:
                b.update(parts=facts["parts"], nets=facts["nets"], bottom=facts.get("bottom", 0), traces=facts["traces"], outline=facts["outline"])
                b.update({k: facts[k] for k in ("routable", "apart") if k in facts})
                b.update({k: facts[k] for k in ("placement", "copper") if k in facts})
            elif facts and "error" in facts:
                b["error"] = facts["error"]
            work_pcb = pj.root / "build" / "pcb"
            b["seeded"] = (work_pcb / "blocks.json").exists()
            b["placed"] = _placed_by(work_pcb, board.stem)
            b["outlined"] = any(work_pcb.glob(f"{board.stem}.before-outline.*"))      # seed's own outline is not the brief's
            fab = _fab_set(pj.root, board)
            if fab:
                b["fab"] = fab
            if board.suffix == ".kicad_pcb":
                bodies, why = _bodies(board)
                if bodies:
                    b["no_body"] = bodies
                    open_.append(_open(f"NO 3D BODY: {why.split(': ', 1)[-1].split('. Fix: ')[0]}",
                                       why.split(". Fix: ", 1)[-1] + " (pcb fab refuses the board until then)"))
            entry["board"] = b
            if sheet.exists() and _mtime(board) + 60 < _mtime(sheet):
                # update keeps what was placed and routed; seed starts the board
                # over, and only KiCad has an update (svf3)
                open_.append(_open(f"{board.name} was seeded from an older sheet",
                                   f"pcb update {_rel(pj, sheet)}: the sheet's changes onto the board, its placement and copper kept"
                                   if t == "kicad" else f"pcb seed {_rel(pj, sheet)} again when the sheet settles"))
        out.append(entry)
    return out, open_


def _bodies(board: Path) -> tuple[list[str], str]:
    """(["REF FOOTPRINT: why"] for each part KiCad would show without a body,
    the refusal pcb fab gives), through lib/parts_cache.py with
    the tools' own PARTS_LIB. "It is never okay to not have model files" (12/14)."""
    try:
        from . import kicad_cli, parts_repo
        pc = parts_repo.cache()
        gs = str(kicad_cli.parts_lib())
        return ["%s %s: %s" % g for g in pc.board_bodies(str(board), parts_lib=gs)], pc.bodies_refusal(str(board), parts_lib=gs)
    except (SystemExit, Exception) as e:          # no parts repo is said where the build needs it
        return [], ""


def machine(boards: bool) -> list[dict]:
    """KiCad's PARTS_LIB on this machine, wrong or missing, as an open item; said
    only for a design with a KiCad board (sch status, the board line's check)."""
    if not boards:
        return []
    try:
        from . import kicad_cli, parts_repo
        why = parts_repo.cache().kicad_gs_lib_refusal(str(kicad_cli.parts_lib()))
    except (SystemExit, Exception):
        return []
    if not why:
        return []
    what, _, do = why.partition(" Fix: ")
    return [_open("KICAD PARTS_LIB WRONG: " + what, do)]


def _board_line(b: dict) -> str:
    if "error" in b:
        return f"{b['file']} unreadable: {b['error']}"
    if "parts" not in b:
        return b["file"]
    s = f"{b['file']} {b['when']}: {b['parts']} parts" + (f" ({b['bottom']} on the bottom)" if b.get("bottom") else "") + f", {b['nets']} nets"
    s += f", {b['traces']} traces" if b["traces"] else ", no traces"
    s += _how(b)
    if b.get("no_body"):
        s += f", NO 3D BODY on {len(b['no_body'])} part(s): " + "; ".join(b["no_body"][:4]) + (" ..." if len(b["no_body"]) > 4 else "")
    if not b["outline"]:
        s += ", no outline"
    for key in ("placement", "copper"):
        if b.get(key):
            s += f", {key} {_signed(b[key])}"
    if b.get("fab"):
        f = b["fab"]
        s += f", fab set {f['when']}" + ("" if f["complete"] else " (incomplete)") + ("" if f["current"] else " (older than the board)")
    return s


def _how(b: dict) -> str:
    """", seeded, placed with put": how the board came to stand as it does."""
    s = ", seeded" if b.get("seeded") else ""
    if b.get("placed"):
        s += ", placed with " + ", ".join(b["placed"])
    return s


def _routed(e: dict) -> str:
    b = e["board"]
    if "routable" not in b:
        return f"{e['name']}: {b['traces']} traces"
    apart = b.get("apart") or []
    s = f"{e['name']}: {b['routable'] - len(apart)} of {b['routable']} nets complete, {b['traces']} traces"
    return s + (f"; apart: {', '.join(apart[:4])}" + (f" and {len(apart) - 4} more" if len(apart) > 4 else "") if apart else "")


def _signed(e: dict) -> str:
    return {"fresh": "signed", "stale": "stale", "empty": "not looked at"}.get(e["state"], e["state"]) + \
        (f" (round {e['round']})" if e.get("round") else "")


def _sim_saw(report: Path, circ: Path) -> bool:
    """Did the last sim run on this circuit's netlist? The report's first
    line carries the netlist hash; a near, tuck or plan line leaves it alone
    (svf). A report from before the hash falls back to the mtimes."""
    if not circ.exists():
        return True
    m = re.search(r"netlist ([0-9a-f]{16})", report.read_text().split("\n", 1)[0])
    if m is None:
        return _mtime(report) >= _mtime(circ)
    from . import circuit
    try:
        return m.group(1) == circuit.netlist_sha(circ)
    except Exception:
        return False


def _benches(docs: Path) -> list[Path]:
    """docs/sim.txt first, then each docs/sim-*.txt. docs/answered/ holds a
    pasted block's benches as records and is not read."""
    main = docs / "sim.txt"
    return ([main] if main.is_file() else []) + sorted(docs.glob("sim-*.txt"))


def sim_report(root: Path, bench: Path) -> Path:
    """Where `sim` writes this bench's report: build/sim/ for sim.txt,
    build/sim/STEM/ for any other (sim.cli.workdir)."""
    base = root / "build" / "sim"
    if bench.name == "sim.txt":
        return base / "report.txt"
    return base / (bench.stem.removeprefix("sim-") or bench.stem) / "report.txt"


def _bench_row(pj, bench: Path, circ: Path) -> dict:
    report = sim_report(pj.root, bench)
    text = report.read_text().strip() if report.exists() else ""
    last = text.splitlines()[-1] if text else ""
    current = report.exists() and _mtime(report) >= _mtime(bench) and _sim_saw(report, circ)
    passed = current and last.startswith("DONE")
    # a bench naming nets the circuit lacks is another circuit's: thermo's
    # docs/ held four of its blocks' benches, each failing on the block's
    # net names (run 2). A block's bench stays with the block
    misfit = next((l[len("FAIL bench: "):] for l in text.splitlines() if l.startswith("FAIL bench: ")), None) if current else None
    detail = (f"{sum(1 for l in text.splitlines() if l.startswith('ok'))} requirements hold" if passed
              else "not run" if not report.exists() else "older than the circuit or the bench" if not current
              else f"does not fit the circuit: {misfit}" if misfit else last)
    # a chip the run left out for want of a model: rerunning sim cannot pass
    # until it is filed, so the open line names the filing (block2#6)
    no_model = re.findall(r"^left out: (\S+) \((.+?)\): no model for it", text, re.M) if current and not passed else []
    return {"bench": bench.name, "passed": passed, "current": current, "detail": detail, "misfit": misfit,
            "report": report, "no_model": no_model}


def stages(pj) -> tuple[list[dict], list[dict], list[dict]]:
    from . import review
    st: list[dict] = []
    open_: list[dict] = []

    circ = pj.circuit
    if circ.exists():
        parts, nets, blocks, plan = _circuit_facts(circ)
        st.append({"name": "circuit", "done": plan, "when": _when(circ),
                   "detail": f"{parts} parts, {nets} nets, {blocks} blocks" + ("" if plan else ", no plan line")})
    else:
        st.append({"name": "circuit", "done": False, "when": None, "detail": f"no docs/{pj.name}.txt"})

    # the heat a stated current makes in a pass element, asked while the part
    # can still change: two dry runs of an LDO block worked out 0.85 W in a
    # SOT-23-5 by hand, and nothing asked (block#9)
    if circ.exists():
        from . import heat
        try:
            open_ += [_open(w, d) for w, d in heat.findings(circ, _tilde(pj.root))]
        except Exception as e:                      # status reads every design; the verb itself raises
            open_.append(_open(f"heat: not asked ({type(e).__name__}: {e})", f"sch heat {_tilde(pj.root)}"))

    # a sim answers a question the plan asks: a design with
    # none has no sim row, whatever benches sit in its docs; a library
    # block's own bench is the answer it was made with
    main = circ.parent / "sim.txt"
    asks = _questions(circ) if circ.exists() else []
    if asks and not main.is_file():
        st.append({"name": "sim", "done": False, "when": None, "detail": f"no bench for the plan's question: {asks[0]}"})
        open_.append(_open(f"the plan asks \"{asks[0]}\" and no bench answers it", f"sim init {_tilde(pj.root)}"))
    elif main.is_file() and (asks or _library_block(pj)):
        # docs/sim.txt answers the plan's question (sim init drafts it) and
        # is the one that gates. Each other bench has its own report under
        # build/sim/STEM/ and is named beside it; one shared report.txt
        # showed whichever bench ran last (thermo run 2). An other
        # bench never run is not asked for: a sim answers a question
        rows = [_bench_row(pj, b, circ) for b in _benches(circ.parent)]
        head, rest = rows[0], rows[1:]
        st.append({"name": "sim", "done": head["passed"], "when": _when(head["report"]) if head["passed"] else None,
                   "detail": head["detail"] + "".join(f"; {r['bench']}: {r['detail']}" for r in rest)})
        for r in rows:
            cmd = f"sim {_tilde(pj.root)}" + ("" if r is head else f" --bench docs/{r['bench']}")
            if r["misfit"]:
                open_.append(_open(f"{r['bench']} does not fit the circuit ({r['misfit']}): a block's bench stays with the block",
                                   f"mv docs/{r['bench']} docs/answered/ (a record, not a run), or fix it to this circuit's nets"))
            elif r is head and not r["passed"] and r["no_model"]:
                for ref, mpn in r["no_model"]:
                    open_.append(_open(f"the last sim left {ref} ({mpn}) out: no model is filed for it, and the bench "
                                       f"cannot pass without it", f"parts model {mpn} FILE.lib (the maker's SPICE model), then {cmd}"))
            elif r is head and not r["passed"]:
                open_.append(_open("the bench's requirements are not shown to hold" if r["current"]
                                   else "sim not run since the circuit or bench changed", cmd))
            elif r is not head and r["current"] and not r["passed"]:
                open_.append(_open(f"{r['bench']}: {r['detail']}", cmd))

    # the sheet: the newest staged build, whichever target it was for
    stagings = [f for f in (_staged(pj, t) for t in TARGETS) if f is not None]
    staged = max(stagings, key=_mtime, default=None)
    built = staged is not None or pj.layout.exists()
    built_at = _mtime(staged) if staged else _mtime(pj.layout)
    target = next((t for t in TARGETS if staged is not None and _staged(pj, t) == staged), None)
    build = f"sch build docs/{pj.name}.txt --for {target or 'kicad'}"
    score = _score(pj.report)
    tiles = sorted(pj.tiles.glob("*.svg")) if pj.tiles.exists() else []
    st.append({"name": "sheet", "done": built, "when": _when(staged or pj.layout) if built else None,
               "detail": (f"{len(tiles)} tiles" + (f", {score}" if score else "") + (f", built for {target}" if target else "")) if built else "not built"})
    fails = _fails(pj.report) if built else []
    # a bare pin is the placer's to fix, not a person's: its block redrawn on
    # the kept sheet. "fix it in the circuit file" sent the OnBoard hub to
    # hand-patched layout.json instead
    owner = {}
    if built and pj.circuit.exists():
        for line in pj.circuit.read_text(errors="replace").splitlines():
            w = line.split("#", 1)[0].split()
            if len(w) > 2 and w[0] == "block":
                owner.update({r: w[1] for r in w[2:]})

    def _fix(f: str) -> str:
        m = re.search(r"bare:\s+(\S+?)\.\S+ has neither", f)
        if m and m.group(1) in owner:
            return f"sch rebuild docs/{pj.name}.txt --block {owner[m.group(1)]}, then look at its tile"
        return f"fix it in docs/{pj.name}.txt or with sch edit, then {build}"
    open_ += [_open(f, _fix(f)) for f in fails]
    open_ += [_open(d, "was that net renamed by hand? name it on the paste instead, or accept the redraw and rebuild")
              for d in (_dropped(pj.report) if built else [])]

    tg, topen = targets(pj, built_at)
    promoted = [e for e in tg if e.get("sheet", {}).get("file")]
    # a pulled one-sheet drawing is gated like any other: the replay after the
    # pull recorded its tiles as the person's look. A design of pages
    # has no tiles yet and answers to the windows an agent drew on.
    pulled, paged = None, False
    try:
        lay = json.loads(pj.layout.read_text()) if pj.layout.exists() else {}
        pulled, paged = lay.get("pulled"), bool(lay.get("pulled_pages"))
    except Exception:
        pass
    reasons = review.gate(pj) if built and not paged else []
    edited = review.pages_edited(pj) if built and paged else []
    if edited:
        reasons = review.window_gate(pj, edited)
    fresh = sum(1 for _, s, _ in (review.state(pj) if built and pj.review.exists() else []) if s == "fresh")
    reviewed = built and not reasons and bool(promoted)
    if built and pulled and edited:
        detail = (f"pulled {pulled.get('when', '')[:10]}, {len(edited)} page(s) drawn on since by sch: "
                  + (f"{len(edited) - len(reasons)} of {len(edited)} looked at by the drafter" if reasons else "every one looked at by the drafter"))
        open_ += [_open(f"drafter's move (yours to take): {n}", "sch edit PAGE, or leave it") for n in review.window_notes(pj, edited)]
    elif built and paged:
        detail = f"replayed from {pulled.get('sheet')} (pulled {pulled.get('when', '')[11:19]}); the look is the person's"
    elif built and pulled and not reasons and not str(pulled.get("signed") or "").startswith("no"):
        # a pull of the sheet as sch wrote it is nobody's drawing (svf run 4)
        detail = f"{fresh} of {len(tiles)} tiles fresh, the person's drawing pulled {pulled.get('when', '')[:10]} and every change since looked at"
    elif built:
        detail = f"{fresh} of {len(tiles)} tiles fresh"
        n_sealed = sum(1 for v in review.seals(pj).values() if "sealed" in v)
        if n_sealed:
            detail += f" ({n_sealed} sealed by their library blocks)"
        if not reasons and not promoted:
            detail += "; no target has the sheet"
            open_.append(_open("the gate holds but no target has the sheet", build))
        if promoted:
            detail += ", " + ", ".join(e["name"] for e in promoted)
    else:
        detail = "waits for a sheet"
    st.append({"name": "review", "done": reviewed, "when": max((_when(pj.sheet(e["name"])) for e in promoted), default=None) if reviewed else None, "detail": detail})
    if built and reasons and edited:
        open_ += [_open(f"page {r}", "the drafter on that window: " + review.call("PAGE.kicad_sch", "NAME=sheet")) for r in reasons]
    elif built and reasons:
        # a tile the drafter said no to goes back to pin-blocks.md; one not looked at yet goes to the look
        open_ += [_open(f"tile {r}", review.fix_no(pj, r.split(":")[0]) if ": open — " in r or ": rules — " in r else review.call(pj.root))
                  for r in reasons]
    open_ += topen

    boards = [e for e in tg if "board" in e]
    # every net joined, where the connectivity was read; a board whose
    # reader is missing falls back to "has copper"
    routed = [e for e in boards if e["board"].get("traces") and not e["board"].get("apart")]
    def _bd(e):
        b = e["board"]
        return (f"{e['name']}: " + (f"{b['parts']} parts" if "parts" in b else b["file"]) + _how(b)
                + (f", NO 3D BODY on {len(b['no_body'])} part(s)" if b.get("no_body") else ""))
    open_ += machine(any(str(e["board"].get("file", "")).endswith(".kicad_pcb") for e in boards))
    st.append({"name": "board", "done": bool(boards), "when": max((e["board"]["when"] for e in boards), default=None),
               "detail": ", ".join(_bd(e) for e in boards) or "not seeded"})
    placed = [e for e in boards if (e["board"].get("placement") or {}).get("state") == "fresh"]
    st.append({"name": "placement", "done": bool(placed), "when": max((e["board"]["when"] for e in placed), default=None),
               "detail": ", ".join(f"{e['name']}: {_signed(e['board']['placement'])}" for e in boards if e["board"].get("placement"))
                         or ("not read (pcb is not beside sch)" if boards else "waits for a board")})
    st.append({"name": "routed", "done": bool(routed), "when": max((e["board"]["when"] for e in routed), default=None),
               "detail": ", ".join(_routed(e) for e in boards if e["board"].get("traces")) or ("no traces" if boards else "waits for a board")})
    clean = [e for e in routed if (e["board"].get("copper") or {}).get("state") == "fresh"]
    st.append({"name": "copper", "done": bool(clean), "when": max((e["board"]["when"] for e in clean), default=None),
               "detail": ", ".join(f"{e['name']}: {_signed(e['board']['copper'])}" for e in routed if e["board"].get("copper"))
                         or ("waits for copper" if boards else "waits for a board")})

    outs = [p for p in (pj.pdf, pj.bom) if p.exists()]
    newest_sheet = max((_mtime(pj.sheet(e["name"])) for e in promoted), default=0.0)
    current = bool(outs) and bool(promoted) and all(_mtime(p) + 60 >= newest_sheet for p in outs)
    st.append({"name": "outputs", "done": current, "when": _when(outs[0]) if current else None,
               "detail": ", ".join(p.name for p in outs) + ("" if current or not outs else " (older than the sheet)") if outs else "no pdf, no bom"})

    fabs = [e for e in boards if e["board"].get("fab")]
    made = [e for e in fabs if e["board"]["fab"]["complete"] and e["board"]["fab"]["current"]]
    st.append({"name": "fab", "done": bool(made), "when": max((e["board"]["fab"]["when"] for e in made), default=None),
               "detail": ", ".join(f"{e['name']}: " + ", ".join(Path(f).name for f in e["board"]["fab"]["files"])
                                   + ("" if e["board"]["fab"]["current"] else " (older than the board)") for e in fabs)
                         or ("no fab set" if boards else "waits for a board")})

    from .tidy import MARK, unpromoted, waits_for_look
    # a sheet whose checks pass waits for the look, not for tidy: the build
    # said "the look first" while this line said `do: sch tidy`, and tidy
    # handed the unsigned sheet over (block2#14, board2#10)
    looking = waits_for_look(pj)
    for t, sheet in unpromoted(pj):
        open_.append(_open(f"{t}/ has no sheet: {sheet.name} has not passed the gate and waits in build/sch"
                           + (" for the look" if looking else ""),
                           f"{review.call(pj.root)}; the build after the sign promotes it" if looking
                           else f"sch tidy {_tilde(pj.root)} (hands it over unsigned, for hand edits)"))
    if (pj.work / MARK).exists():
        first = (pj.work / MARK).read_text(errors="replace").splitlines()[0]
        fails = pj.report.exists() and any(l.startswith("FAIL") for l in pj.report.read_text(errors="replace").splitlines())
        if not fails and review.gate(pj):
            # only the look is owed: nothing to fix in an EDA (block#11, board#11)
            open_.append(_open(f"handed over, not yet signed: {first}",
                               f"{review.call(pj.root)}; the build after the sign promotes it and removes build/sch/{MARK}"))
        else:
            open_.append(_open(f"handed over, not yet passing: {first}",
                               f"fix it in the EDA, then sch pull and sch build; build/sch/{MARK} says what failed"))
    untidy = pj.untidy()
    if untidy:
        open_.append(_open(f"{len(untidy)} target file(s) at the root: " + ", ".join(f.name for f in untidy[:4]) + (" ..." if len(untidy) > 4 else ""),
                           f"sch tidy {_tilde(pj.root)}"))
    return st, open_, tg


def next_command(pj, st: list[dict], open_: list[dict], tg: list[dict]) -> str:
    by = {s["name"]: s for s in st}
    fails = [o for o in open_ if o["what"].startswith("FAIL")]
    if fails:
        return fails[0]["do"]
    saved = [o for o in open_ if "saved after the build" in o["what"]]
    if saved:                                    # build refuses a sheet the EDA saved since; pull first
        return saved[0]["do"]
    target = next((e["name"] for e in tg if e.get("sheet", {}).get("file")), None) or (tg[0]["name"] if tg else "kicad")
    build = f"sch build docs/{pj.name}.txt --for {target}"
    from .circuit import parse
    if pj.circuit.is_file() and parse(pj.circuit).pages:   # the writer draws one sheet: the pulled pages are the drawing
        build = (f"nothing to build: native pages are not built yet, so the {target}/ pages stand as the drawing; "
                 f"sch look PAGE.kicad_sch shows one")
    if not by["circuit"]["done"]:
        return f"write docs/{pj.name}.txt: parts, nets, blocks, and a plan line; {review.before_drafting()}"
    hot = [o for o in open_ if o["what"].startswith("heat: ")]
    if hot:
        return hot[0]["do"]
    if "sim" in by and not by["sim"]["done"]:
        return next((o["do"] for o in open_ if o["do"].startswith(("parts model ", "sim "))), f"sim {_tilde(pj.root)}")
    if not by["sheet"]["done"]:
        return build if build.startswith("nothing") else f"{build}   ({review.before_drafting()})"
    if not by["review"]["done"]:
        nos = [o for o in open_ if o["what"].startswith("tile ") and o["do"].startswith("sch rules ")]
        if nos:
            return nos[0]["do"]
        return review.call(pj.root) if any(o["what"].startswith("tile ") for o in open_) else build
    if _library_block(pj):
        # a shelf block is carded and pasted, never seeded (a reviewed
        # block's next line said `pcb seed`)
        # .. and pasted from a pulled drawing: a rebuild drops `pulled`, and the next line said
        # "nothing" while `sch paste` refused the block (the three TPS63020 blocks, 12/3)
        if _built_not_pulled(pj):
            return f"sch pull {_rel(pj, pj.sheet(target))}, twice, so `sch paste` can carry the drawing"
        return f"sch card {_tilde(pj.root)}" if not pj.card.exists() else \
            f"nothing: the block is carded; sch paste DESIGN {pj.root.name} puts it in a design"
    behind = [o for o in open_ if "the staged build is newer than" in o["what"]]
    if behind:
        # the sheet is behind the reviewed build: write it before the board
        # is seeded from it (Micro J: `next: pcb seed` beside an open
        # hand-over seeded the board from the older sheet)
        t_behind = behind[0]["what"].split(":")[0]
        return f"sch build docs/{pj.name}.txt --for {t_behind}"
    if not by["board"]["done"]:
        return f"pcb seed {_rel(pj, pj.sheet(target))}"
    e = next(e for e in tg if "board" in e)
    bfile = e["board"]["file"]
    look = review.tool_call("pcb_review", root=pj.root, board=bfile)
    signs = bool(e["board"].get("placement"))           # pcb's reader stands beside sch
    if signs and not by["placement"]["done"]:
        return _placing(pj, e["board"], bfile, look)
    if not by["routed"]["done"]:
        if signs:
            return f"route {bfile} by ~/tools/pcb/docs/routing.md (the router agent)"
        return f"pcb propose {bfile} --block NAME per block, then route in {e['name']}"
    if signs and not by["copper"]["done"]:
        return review.tool_call("pcb_review", root=pj.root, board=bfile, copper=True)
    if not by["outputs"]["done"]:
        return f"{build}   (pdf and bom are older than the sheet)"
    if signs and not by["fab"]["done"]:
        return f"pcb fab {bfile}"
    if open_:
        return open_[0]["do"]
    if signs:
        return "nothing: the fab set is written; the quote and the order are process.md 9"
    return "nothing: order it, or change the circuit"



def _placing(pj, b: dict, bfile: str, look: str) -> str:
    """The next step of process.md 6 on a board not yet signed: the
    outline, the connectors and chips put, the MCU's pins searched, the
    blocks proposed (or stamped), the mounting, then the look. After seed,
    next: said `pcb tuck` and skipped the outline and the pins (thermo);
    it said tuck after propose replaced it (midi dry run)."""
    placed = b.get("placed") or []
    move = ((b.get("placement") or {}).get("move") or "").strip()
    if move and not move.lower().startswith("nothing"):
        return f"the move{'s' if '; move 2: ' in move else ''} the placement look named: {move}; then {look}"
    if b.get("traces") and b.get("outline") and not {"tuck", "propose", "stamp"} & set(placed):
        # copper inside an outline is a placed board, whoever placed it: the
        # put records are not the test. midi (routed 28/28, copper signed,
        # placed by hand) was sent back to "pcb put the connectors first"
        return look
    pins = f"sch pins {_tilde(pj.root)} --search (an MCU board; a board with no MCU skips it)"
    tuck = f"pcb propose {bfile} --block NAME per block about its root (a block with a record: pcb stamp)"
    if not placed and (not b.get("outline", True) or not b.get("outlined")):
        return (f"pcb outline --rect W H --into {bfile} (the brief's size); then the connectors and chips "
                f"by pcb put, {pins}, {tuck} (process.md 6; a bigger board by sections, ~/tools/pcb/docs/sections.md)")
    if not placed:
        return (f'pcb put {bfile} "put J1 X Y DEG", the connectors first, then the MCU and the chips, each block root by hand; '
                f"then {pins}, then {tuck} (process.md 6)")
    if not {"tuck", "propose", "stamp"} & set(placed):
        return f"{pins}, then {tuck} (process.md 6)"
    return f"the mounting (ears or holes, process.md 6) if the outline has none, pcb report, then {look}"


def kind(pj) -> str:
    """What the design is, read off its files: a library block, a design
    of pages, a design sch builds, or one never built. The verbs that work
    differ by kind, so this is the first thing a cold agent is told."""
    if pj.root.parent.name in ("blocks", "pins") and pj.root.parent.parent.name == "library":
        return "block"
    try:
        from .circuit import parse
        if pj.circuit.is_file() and parse(pj.circuit).pages:
            return "pages"
    except ValueError:
        pass
    return "built" if pj.tiles.is_dir() and any(pj.tiles.glob("*.svg")) else "new"


def shape(pj) -> list[dict]:
    """What keeps the design out of shape, each with the command that fixes
    it; empty when it is in shape. Read off the folder."""
    from . import tidy
    out = []
    wrong = tidy.shape(pj)
    if wrong:
        out.append(_open("untidy: " + "; ".join(wrong), f"sch tidy {_tilde(pj.root)}"))
    if not pj.circuit.is_file():
        out.append(_open("no circuit file", f"sch adopt {_tilde(pj.root)}"))
    elif kind(pj) == "pages":
        out.append(_open("pages: sch build draws one sheet and native pages are not built yet",
                         "nothing to run: the KiCad pages stand as they are until native pages are built"))
    if pj.circuit.is_file():
        from .project import _circuit_in
        copies = [t.name for t in _circuit_in(pj.root) if t != pj.circuit]
        if copies:
            out.append(_open(f"several circuit .txt: {', '.join(copies)} beside {pj.circuit.name}", f"sch adopt {_tilde(pj.root)}"))
    # a stray .txt at the root is listed, never parsed (power-buck's brief.txt)
    stray = [t.name for t in sorted(pj.root.glob("*.txt")) if t != pj.circuit and not t.name.endswith((".report.txt", ".review.txt"))]
    if stray:
        out.append(_open(f"{', '.join(stray)} at the root, not the circuit file", f"sch tidy {_tilde(pj.root)} (into docs/)"))
    return out


def folder_shape(root: Path, why: str) -> dict:
    """A status for a folder `project` cannot resolve (no circuit file, or
    several), so status still says what is wrong and what fixes it."""
    return {"name": root.name, "root": _tilde(root), "kind": "unknown", "stage": "out of shape", "stages": [],
            "targets": [], "tiles": [], "shape": [_open(why, f"sch adopt {_tilde(root)}")],
            "open": [_open(why, f"sch adopt {_tilde(root)}")], "next": f"sch adopt {_tilde(root)}",
            "deliverables": {}, "read": datetime.now().strftime("%Y-%m-%d %H:%M")}

def status(pj) -> dict:
    bad = _unparsed(pj)
    if bad:
        # listed, not a traceback: the file status was pointed at does not
        # read as a circuit file, and the design names no other
        others = [_rel(pj, t) for t in sorted(pj.root.glob("*.txt")) + sorted(pj.docs.glob("*.txt")) if t != pj.circuit]
        what = f"{_rel(pj, pj.circuit)} is not a circuit file ({bad})"
        do = (f"sch status on the design's circuit file" + (f" (the .txt here: {', '.join(others)})" if others else "")
              + f", or write docs/{pj.name}.txt: parts, nets, blocks, and a plan line")
        return {"name": pj.name, "root": _tilde(pj.root), "kind": "new", "shape": [_open(what, do)], "stage": "none",
                "stages": [{"name": "circuit", "done": False, "when": None, "detail": what}], "drawn": [], "targets": [],
                "tiles": [], "open": [_open(what, do)], "next": do, "deliverables": {},
                "read": datetime.now().strftime("%Y-%m-%d %H:%M")}
    st, open_, tg = stages(pj)
    stage = "none"
    for s in st:
        if not s["done"]:
            break
        stage = s["name"]
    reviewed = next(s for s in st if s["name"] == "review")["done"]
    from .tidy import MARK
    handed = (pj.work / MARK).exists()              # a sheet tidy handed over is in the folder, not delivered
    deliverables = {e["name"]: str(pj.sheet(e["name"])) for e in tg if e.get("sheet", {}).get("file")} if reviewed and not handed else {}
    rn = review.rounds(pj) if pj.review.exists() else {}
    tiles = [{"tile": t, "state": s_, "detail": d, "round": rn.get(t, 0)}
             for t, s_, d in (review.state(pj) if pj.review.exists() else [])]
    from . import drawn
    out = {"name": pj.name, "root": _tilde(pj.root), "kind": kind(pj), "shape": shape(pj), "stage": stage,
            "stages": st, "drawn": drawn.rows(drawn.read(pj.layout)), "targets": tg, "tiles": tiles, "open": open_,
            "next": next_command(pj, st, open_, tg), "deliverables": deliverables,
            "read": datetime.now().strftime("%Y-%m-%d %H:%M")}
    note = block_note(pj, out["kind"])
    if note:
        out["note"] = note
    return out


BLOCK_NOTE = ("one block with flagged terminals, outside the library: if it is a library block, it is drafted here "
              "like a design (build, the look, sch card) and becomes kind: block when its folder lands in "
              "{lib}/NAME; until then status gives it a board's stages, which a block never takes")


def block_note(pj, k: str) -> str | None:
    """What status says of a block drafted outside library/blocks: the kind
    is read off the folder's place, so it reads as a design (block#1,
    block#4). A note, not a kind: one block with flags is also a
    small design."""
    if k not in ("new", "built"):
        return None
    try:
        from .circuit import parse
        st = parse(pj.circuit)
    except (ValueError, OSError):
        return None
    if len(st.blocks) == 1 and st.terminals and not st.pages:
        from .card import LIBRARY
        return BLOCK_NOTE.format(lib=_tilde(LIBRARY))
    return None


def render(s: dict) -> str:
    lines = [f"{s['name']}  {s['root']}", f"  kind:  {s.get('kind', '?')}"]
    if s.get("note"):
        lines.append(f"  note:  {s['note']}")
    if s.get("shape"):
        for o in s["shape"]:
            lines.append(f"  shape: {o['what']}\n         do: {o['do']}")
    else:
        lines.append("  shape: in shape")
    for st in s["stages"]:
        lines.append(f"  {'done' if st['done'] else '    '}  {st['name']:9} {st['when'] or '':16} {st['detail']}")
    from .drawn import line
    lines += [f"  {line(r)}" for r in s.get("drawn", [])]
    for e in s.get("targets", []):
        bits = []
        sh = e.get("sheet")
        if sh:
            if sh.get("file"):
                bits.append(f"sheet {sh['file']} {sh['when']}" + (" (saved after the build)" if sh.get("saved_after_build") else "")
                            + (" (older than the staged build)" if sh.get("older_than_build") else ""))
            else:
                bits.append(f"sheet staged only ({sh.get('staged')})")
        if e.get("board"):
            bits.append("board " + _board_line(e["board"]))
        lines.append(f"  {e['name']:9}" + ("\n" + " " * 11).join(bits))
    for o in s["open"]:
        lines.append(f"  open: {o['what']}\n        do: {o['do']}")
    lines.append(f"  next: {s['next']}")
    return "\n".join(lines)


def registered() -> list[tuple[str, Path]]:
    from .project import registered as r
    return r()


def named(arg: str) -> str:
    from .project import resolve
    return resolve(arg)


def all_designs() -> list[dict]:
    from .project import project
    rows = []
    for name, folder in registered():
        if not folder.is_dir():
            rows.append({"name": name, "root": _tilde(folder), "stage": "missing", "stages": [], "targets": [], "open": [_open(f"no folder {_tilde(folder)}", "fix the line in ~/tools/designs")], "next": "fix the line in ~/tools/designs", "deliverables": {}})
            continue
        try:
            s = status(project(folder))
        except SystemExit as e:
            row = folder_shape(folder, str(e).split(": ", 1)[-1])
            row["name"] = name
            rows.append(row)
            continue
        s["name"] = name
        rows.append(s)
    return rows


def table(rows: list[dict]) -> str:
    w = max((len(r["name"]) for r in rows), default=6)
    out = [f"{'design':{w}}  {'stage':8} {'when':16} {'targets':16} {'open':4}  next"]
    for r in rows:
        when = max((s["when"] for s in r["stages"] if s["when"]), default="") if r["stages"] else ""
        tg = " ".join(e["name"][:2] + ("*" if e.get("sheet", {}).get("file") else "") + ("+" if e.get("board") else "") for e in r.get("targets", []))
        out.append(f"{r['name']:{w}}  {r['stage']:8} {when:16} {tg:16} {len(r['open']):4}  {r['next']}")
    return "\n".join(out)
