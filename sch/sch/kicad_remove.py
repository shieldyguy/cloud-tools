# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch remove on a KiCad sheet: parts off an existing NAME.kicad_sch by
refdes, the way a person deletes them in the editor. The symbol goes,
so does each wire segment that ended on one of its pins, and any
no-connect marker on those pins. Everything else stays where it is:
the other parts, their wires, the labels, the junctions. A wire end or
a label left reaching nothing is reported with its place, so the
person can wire the replacement and the next pull reads the sheet as
drawn. The symbol's entry in lib_symbols stays; KiCad ignores an unused
one. Nothing is redrawn (an edit never rebuilds a sheet
someone has been massaging)."""
from __future__ import annotations

import sys
from pathlib import Path

from . import sexpr
from .sexpr import dump

TOL = 0.02          # mm: two sheet points that are the same point


def _same(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return abs(a[0] - b[0]) < TOL and abs(a[1] - b[1]) < TOL


def _on_segment(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> bool:
    """p lies on the segment a-b (ends included), for the axis-aligned and
    diagonal wires KiCad draws."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    if px < min(ax, bx) - TOL or px > max(ax, bx) + TOL or py < min(ay, by) - TOL or py > max(ay, by) + TOL:
        return False
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    return abs(cross) < TOL * max(1.0, abs(bx - ax) + abs(by - ay))


def _ref(node: list) -> str:
    for p in sexpr.find(node, "property"):
        if len(p) > 2 and str(p[1]) == "Reference":
            return str(p[2])
    return ""


def _wire_pts(node: list) -> list[tuple[float, float]]:
    return [(float(p[1]), float(p[2])) for p in sexpr.find(sexpr.get(node, "pts") or [], "xy")]


def remove(path: Path, refs: list[str]) -> int:
    from .kicad_in import contents
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        print(f"{path}: not a KiCad schematic", file=sys.stderr)
        return 2
    c = contents(path)
    # Every symbol the sheet draws, by the refdes it carries -- not only the
    # parts. A rail symbol and a PWR_FLAG reach `contents` as ports, which
    # carry no refdes, so a lookup through c.symbols could not name one and
    # this verb refused the very orphans it makes (removing D4 left
    # #PWR26 and #PWR68 standing, and `sch check` then failed the sheet on
    # them with nothing able to clear them).
    drawn = {_ref(n): n for n in top
             if isinstance(n, list) and n and n[0] == "symbol" and _ref(n)}
    missing = [r for r in refs if r not in drawn]
    if missing:
        print(f"not on {path.name}: {', '.join(missing)}", file=sys.stderr)
        return 2
    gone = set(refs)
    # the pins that go, in the sheet's frame (contents() keeps Y up)
    pins = {(r, n): (x, -y) for (r, n), (x, y) in c.pin_tips.items() if r in gone}
    # a power symbol's pin is its origin (the same convention the report below
    # reads), so one named here loses its wire the way a part's pin does
    for r in gone:
        if not any(rr == r for rr, _ in pins):
            at = sexpr.floats(drawn[r], "at", 2)
            if at:
                pins[(r, "1")] = (at[0], at[1])
    stays = {(r, n): (x, -y) for (r, n), (x, y) in c.pin_tips.items() if r not in gone}
    names = {r: c.pin_names.get(r, {}) for r in gone}

    keep: list = []
    cut: list[tuple[tuple[str, str], list[tuple[float, float]]]] = []       # (pin, segment) per wire that went
    for node in top:
        if not isinstance(node, list) or not node:
            keep.append(node); continue
        head = node[0]
        if head == "symbol" and _ref(node) in gone:
            continue
        if head == "wire":
            pts = _wire_pts(node)
            hit = next((pin for pin, pt in pins.items() if any(_same(pt, q) for q in pts)), None)
            if hit is not None and len(pts) >= 2:
                cut.append((hit, pts)); continue
        if head == "no_connect":
            at = tuple(sexpr.floats(node, "at", 2))
            if any(_same(at, pt) for pt in pins.values()):
                continue
        keep.append(node)
    top[:] = keep

    # what the cut wires leave behind: an end that now reaches nothing
    wires = [_wire_pts(n) for n in top if isinstance(n, list) and n and n[0] == "wire"]
    labels = [(str(n[1]), tuple(sexpr.floats(n, "at", 2))) for n in top
              if isinstance(n, list) and n and n[0] in ("label", "global_label", "hierarchical_label")]
    junctions = [tuple(sexpr.floats(n, "at", 2)) for n in top if isinstance(n, list) and n and n[0] == "junction"]

    powers = [(po.net, (po.x, -po.y)) for po in c.ports if po.kind in ("vcc", "gnd")]     # a power symbol's pin is its origin
    # which refdes stands at each of those spots, so what is reported can be
    # handed straight back to this verb
    pwr_at: list[tuple[tuple[float, float], str]] = []
    for node in top:
        if isinstance(node, list) and node and node[0] == "symbol":
            at = sexpr.floats(node, "at", 2)
            if at and _ref(node).startswith("#"):
                pwr_at.append(((at[0], at[1]), _ref(node)))

    def pwr_ref(pt) -> str:
        """The refdes standing at this spot, by the same tolerance the rest of
        this module uses: an exact key loses a symbol placed a hundredth off
        the wire end it sits on, and silently drops it from the report."""
        return next((r for at, r in pwr_at if _same(pt, at)), "")

    def reached(pt) -> str:
        if any(_same(pt, p) for p in stays.values()):
            return "a pin"
        for name, at in powers:
            if _same(pt, at):
                return f"power symbol {name}"
        if any(_same(pt, j) for j in junctions):
            return "a junction"
        for name, at in labels:
            if _same(pt, at):
                return f"label {name}"
        for w in wires:
            if any(_same(pt, q) for q in w) or any(_on_segment(pt, w[i], w[i + 1]) for i in range(len(w) - 1)):
                return "a wire"
        return ""

    def ends_here(pt) -> int:
        """How many remaining wires end at pt (a run that turned a corner on
        its way to the pin is two segments; the corner is a wire end)."""
        return sum(1 for w in wires if _same(pt, w[0]) or _same(pt, w[-1]))

    hanging: list[str] = []
    freed: list[str] = []
    freed_refs: list[str] = []
    for (ref, num), pts in cut:
        far = [q for q in pts if not any(_same(q, pt) for pt in pins.values())]
        for q in far:
            where = reached(q)
            if not where:
                hanging.append(f"{q[0]:g} {q[1]:g} (was {ref}.{num})")
            elif where.startswith("power symbol"):
                who = pwr_ref(q)
                if who:
                    freed_refs.append(who)
                freed.append(f"{where[13:]}{' ' + who if who else ''} at {q[0]:g} {q[1]:g} (was {ref}.{num})")
            elif where == "a wire" and ends_here(q) == 1:
                # the run's corner: the segment on the other side now ends in the air
                hanging.append(f"wire end {q[0]:g} {q[1]:g} (the run to {ref}.{num})")
    for name, at in labels:
        if not reached(at):
            hanging.append(f"label {name} at {at[0]:g} {at[1]:g}")

    path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(path)
    for r in refs:
        wired = sorted({n for (rr, n), _ in cut if rr == r}, key=lambda s: (len(s), s))
        pinlist = ", ".join(f"{n} ({names[r].get(n, '')})" if names[r].get(n) else n for n in wired)
        print(f"{r}  removed" + (f"; wires cut at pin {pinlist}" if wired else "; no wire reached it"))
    if freed:
        print("power symbols standing alone now: " + "; ".join(freed))
        if freed_refs:
            # the refdes, so the next command is the report's own words back --
            # quoted, because a bare # opens a comment in bash and the line
            # would paste as this verb with no refs at all
            quoted = " ".join(f"'{r}'" for r in dict.fromkeys(freed_refs))
            print(f"  clear them with: sch remove {path.name} {quoted}")
    if hanging:
        print("reaching nothing now: " + "; ".join(hanging))
    return 0


def dead(path: Path) -> set[str]:
    """The uuids of what `prune` would clear on this sheet as it stands:
    taken before a removal, so the prune after it clears only what the
    removal made dead. An import carries rails that never touched
    a wire (a sheet's list of its ports) and wire ends left open; those
    are the drawing, not leftovers (17 such rails went off the
    client board's relay sheet before this guard)."""
    from .kicad_in import contents
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        return set()
    return _prune(path, doc, top, spare=set(), dry=True)


def prune(path: Path, spare: set[str] | None = None) -> int:
    """`sch remove --prune`: what a block removal leaves, cleared round
    after round until nothing changes. A wire segment with an end
    reaching nothing (no pin, no other wire, no label, no junction), a
    rail symbol whose pin touches no wire and no pin, a junction dot
    fewer than two wires or pins meet at. Anything reaching something
    stays, so a deliberately open wire end on a live run is kept 
    (a colleague's LM74930 block out of the client power sheets left 25 such
    segments, three lone rails and 32 dots). A hierarchical or global
    label is a pin of the page: the wires under one are live however
    little else they reach (LO_BEAM_EN and ACCENT_EN went off the
    client MCU page with the bridges from U1's local labels, and the
    nets broke on the root). `spare` is `dead()` taken before the
    removal: what was already dead is the drawing's own."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        print(f"{path}: not a KiCad schematic", file=sys.stderr)
        return 2
    _prune(path, doc, top, spare or set(), dry=False)
    return 0


def remove_pruned(path: Path, refs: list[str]) -> int:
    """`sch remove --prune`: the parts off, then the prune, judged on the
    whole project's netlist (kicad-cli on the root sheet). The parts'
    pins leave their nets; every other net must come out as it went in.
    A net the removal itself split is said; a net the prune would split
    refuses the prune, and the sheet stays as the removal left it. 0 done,
    1 prune refused (the parts are gone), 2 nothing removed."""
    from . import kicad_cli
    spare = dead(path)
    before, why = kicad_cli.project_nets(path, without=refs)
    rc = remove(path, refs)
    if rc != 0:
        return rc
    unpruned = path.read_text(encoding="utf-8")
    mid = None
    if before is not None:
        mid, _ = kicad_cli.project_nets(path)
        if mid != before:
            print(f"the removal changed a net beyond the parts' own pins (now {kicad_cli.nets_text(mid - before)}; "
                  f"was {kicad_cli.nets_text(before - mid)}): wire the gap it left", file=sys.stderr)
    prune(path, spare)
    if before is None:
        if kicad_cli.root_sheet(path) != path:
            print(f"prune checked on this page only ({why}): a net leaving through a hierarchical label is not compared", file=sys.stderr)
        return 0
    after, _ = kicad_cli.project_nets(path)
    if after != mid:
        path.write_text(unpruned, encoding="utf-8")
        print(f"prune refused: it changes a net of the project (now {kicad_cli.nets_text(after - mid)}; was {kicad_cli.nets_text(mid - after)}); "
              f"the parts are removed and the sheet is as the removal left it. Wire what hangs, then sch edit {path.name} prune", file=sys.stderr)
        return 1
    return 0


def _uuid(node: list) -> str:
    u = sexpr.get(node, "uuid")
    return str(u[1]) if u is not None and len(u) > 1 else ""


def _prune(path: Path, doc: list, top: list, spare: set[str], dry: bool) -> set[str]:
    from .kicad_in import contents
    wires_gone = rails_gone = dots_gone = marks_gone = 0
    gone: set[str] = set()
    import shutil, tempfile
    scratch = Path(tempfile.mkdtemp(prefix="sch-prune-")) / path.name if dry else path
    for _round in range(50):
        scratch.write_text(dump(doc[0]) + "\n", encoding="utf-8")
        c = contents(scratch)
        tips = [(x, -y) for (r, _n), (x, y) in c.pin_tips.items() if not r.startswith("#")]
        # a hierarchical or global label is the page's pin on a net of the project: a wire it sits on is as live as one on a part's pin
        tips += [tuple(sexpr.floats(n, "at", 2)) for n in top if isinstance(n, list) and n and n[0] in ("global_label", "hierarchical_label")]
        rails = [(po.x, -po.y) for po in c.ports if po.kind in ("vcc", "gnd")]
        wires = [(k, _wire_pts(n)) for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "wire"]
        labels = [tuple(sexpr.floats(n, "at", 2)) for n in top
                  if isinstance(n, list) and n and n[0] in ("label", "global_label", "hierarchical_label")]
        dots = [(k, tuple(sexpr.floats(n, "at", 2))) for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "junction"]

        def touches_wire(pt, skip=None) -> int:
            return sum(1 for k, w in wires if k != skip and (any(_same(pt, q) for q in w)
                       or any(_on_segment(pt, w[i], w[i + 1]) for i in range(len(w) - 1))))

        def reached(pt, skip) -> bool:
            return (any(_same(pt, q) for q in tips) or any(_same(pt, q) for q in rails)
                    or any(_same(pt, q) for q in labels) or any(_same(pt, d) for _k, d in dots)
                    or touches_wire(pt, skip) > 0)

        def reached_by_drawing(pt, skip) -> bool:
            return (any(_same(pt, q) for q in tips) or any(_same(pt, q) for q in rails)
                    or any(_same(pt, d) for _k, d in dots) or touches_wire(pt, skip) > 0)

        def labelled(w, k) -> bool:
            # KiCad joins a label anywhere along a wire; an import often
            # leaves the wire's far end past the label, in the air. A wire
            # that reaches nothing but its label is a stub a removal left
            return (any(_on_segment(q, w[i], w[i + 1]) for q in labels for i in range(len(w) - 1))
                    and (reached_by_drawing(w[0], k) or reached_by_drawing(w[-1], k)))

        dead_ = [k for k, w in wires if w and (not reached(w[0], k) or not reached(w[-1], k))
                 and not labelled(w, k) and _uuid(top[k]) not in spare]
        if not dead_:
            # an island of wires that touches no pin, no rail and no page pin
            # (hierarchical or global label) is dead whatever local labels or
            # dots sit on it (stubs two removals left)
            parent = {k: k for k, _w in wires}

            def find(a):
                while parent[a] != a:
                    parent[a] = parent[parent[a]]; a = parent[a]
                return a

            for i, (ka, wa) in enumerate(wires):
                for kb, wb in wires[i + 1:]:
                    if any(_same(p, q) for p in wa for q in wb) or any(_on_segment(p, wb[j], wb[j + 1]) for p in wa for j in range(len(wb) - 1)) \
                            or any(_on_segment(q, wa[j], wa[j + 1]) for q in wb for j in range(len(wa) - 1)):
                        parent[find(ka)] = find(kb)
            live = set()
            for k, w in wires:
                if any(_same(p, q) for p in w for q in tips + rails) or any(_on_segment(q, w[j], w[j + 1]) for q in tips + rails for j in range(len(w) - 1)):
                    live.add(find(k))
            dead_ = [k for k, _w in wires if find(k) not in live and _uuid(top[k]) not in spare]
        if dead_:
            for k in sorted(dead_, reverse=True):
                gone.add(_uuid(top[k])); del top[k]
            wires_gone += len(dead_)
            continue
        dead_ = [k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "symbol" and _ref(n).startswith("#")
                 and not touches_wire(tuple(sexpr.floats(n, "at", 2)))
                 and not any(_same(tuple(sexpr.floats(n, "at", 2)), q) for q in tips) and _uuid(n) not in spare]
        if dead_:
            for k in sorted(dead_, reverse=True):
                gone.add(_uuid(top[k])); del top[k]
            rails_gone += len(dead_)
            continue
        def ways(pt) -> int:
            # the directions a dot joins: a wire ending on it one, a wire running through it two, a pin or rail one
            return sum(1 if any(_same(pt, q) for q in (w[0], w[-1])) else 2 for _k, w in wires
                       if any(_same(pt, q) for q in w) or any(_on_segment(pt, w[i], w[i + 1]) for i in range(len(w) - 1)))

        # a dot joining fewer than three ways marks nothing: two collinear halves of a wire a removed part's
        # tap left (U2's OUT lines once D3-D6 went)
        dead_ = [k for k, d in dots if ways(d) + sum(1 for q in tips + rails if _same(d, q)) < 3 and _uuid(top[k]) not in spare]
        if dead_:
            for k in sorted(dead_, reverse=True):
                gone.add(_uuid(top[k])); del top[k]
            dots_gone += len(dead_)
            continue
        # a no-connect mark left on nothing (the pin or the stub it closed went: a block's nc pins pruned), or on
        # a pin a wire now reaches (U1.40 tagged OUT_FAULT under its old mark: ERC no_connect_connected)
        dead_ = [k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "no_connect"
                 and (any(_same(tuple(sexpr.floats(n, "at", 2)), q) for q in tips)
                      == bool(touches_wire(tuple(sexpr.floats(n, "at", 2))))) and _uuid(n) not in spare]
        if dead_:
            for k in sorted(dead_, reverse=True):
                gone.add(_uuid(top[k])); del top[k]
            marks_gone += len(dead_)
            continue
        break
    if dry:
        return gone
    path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(path)
    print(f"pruned: {wires_gone} wire segment(s), {rails_gone} rail symbol(s), {dots_gone} junction(s)"
          + (f", {marks_gone} no-connect mark(s) on nothing or on a wired pin" if marks_gone else "")
          + (f"; {len(spare)} already-open item(s) of the drawing left alone" if spare else ""))
    return gone


def _parts_lock(sheet) -> None:
    """kicad/parts.lock beside a design's sheet: the parts repo commit, a record."""
    from .parts_repo import stamp
    stamp(sheet.parent)
