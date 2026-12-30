# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A pasted block's board lines, brought from its library block into a design.

    sch paste DESIGN --lines            every block the design pasted
    sch paste DESIGN --lines USB CODEC  those blocks only
    sch paste DESIGN --lines --dry      say what would come, write nothing

A library block's circuit file carries the lines that say how its parts sit
on a board: `near`, `bypass`, `tuck`, `tap`, `put` and `class`. `sch paste`
writes them with the block (the vocabulary lines and the class lines);
a design pasted before a block had them, or put together by hand from the
library's parts, places by nets alone (the dsp-g474's slab). This
brings them, renamed to the design's refs and nets, under a comment naming
the block, beside the block's own line:

    # lines of library block usb-c-esd-5v (USB), brought 2026-10-24

Which library block: the paste's own comment (`# ---- USB: usb-c-esd-5v
pasted from the library on ...`, all a paste records), else a library block
of the copy's name, else the one library block whose parts (LCSC ids) the
copy's are most like, by half or better, with two parts at least in common.

The pairing, never a guess: by order, as `pcb stamp` pairs, when the copy's
block line opens with the library's parts prefix for prefix (parts the
design added after the paste come after) and every library net lands on
one design net; else part by part, each library part with the one copy part
of its LCSC id whose pins meet the parts already paired on the same nets.
A part nothing pairs is named, and a line that names it is dropped and said.

Run twice, it adds nothing: a block whose comment is there was brought, and
is left (delete the comment to bring it again). Without the comment, a line
already there word for word is left, and so is a line the designer wrote
about the same thing: a `bypass` of the same cap, a `tuck` or `tap` of the
same ref or pin, a `near` whose pads one design near line already holds, a
`put` record when any design put line names a part of the copy. A class
merges: a net the design classes keeps the design's class; a class the
design has by name takes the new nets at the design's own numbers; the
library's Default and its glob patterns stay behind.

Every line is checked as the circuit file's reader checks it (a bypass on
its rail, a pin the part has) before the file is written; a line the
reader refuses is dropped and said. The library's files are never changed.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from .card import LIBRARY

BOARD_VERBS = ("near", "bypass", "tuck", "tap", "put")
MARK = "# lines of library block {lib} ({name}), brought {when}"
_MARK_RE = re.compile(r"^#\s*lines of library block (\S+) \((\w+)\), brought (.*)$")
_PASTED_RE = r"^#\s*----\s*{name}:\s*(\S+)\s+pasted from the library"


def _code(raw: str) -> str:
    from .circuit import split_comment
    return split_comment(raw)[0].strip()


def _prefix(ref: str) -> str:
    m = re.match(r"[A-Za-z]+", ref)
    return m.group(0) if m else ref


def _fetch():
    from . import library
    return lambda lcsc, unit="": library.fetch(lcsc, unit)


def marked(lines: list[str]) -> dict[str, str]:
    """copy name -> the library block its lines were brought from."""
    return {m.group(2): m.group(1) for l in lines for m in [_MARK_RE.match(l.strip())] if m}


def library_of(text: str, name: str, lcsc: list[str]) -> tuple[str | None, str]:
    """The library block a copy came from, and how that was told."""
    m = re.search(_PASTED_RE.format(name=re.escape(name)), text, re.M)
    if m and (LIBRARY / m.group(1)).is_dir():
        return m.group(1), "the paste's comment"
    if m:
        return None, f"the paste's comment names {m.group(1)}, which the library no longer has"
    if (LIBRARY / name.lower()).is_dir():
        return name.lower(), "its name"
    mine = Counter(lcsc)
    best: list[tuple[float, str]] = []
    from .project import project
    for folder in sorted(p for p in LIBRARY.iterdir() if (p / "docs").is_dir()):
        try:
            txt = project(folder).circuit
        except Exception:
            continue
        if not txt or not txt.exists():
            continue
        theirs = Counter(l.split()[2] for l in txt.read_text().splitlines()
                         if _code(l).startswith("part ") and len(l.split()) > 2)
        common = sum((mine & theirs).values())
        if common < 2:
            continue
        best.append((common / sum((mine | theirs).values()), folder.name))
    best.sort(reverse=True)
    if not best or best[0][0] < 0.5:
        return None, "no paste comment, and no library block shares half its parts"
    if len(best) > 1 and best[1][0] == best[0][0]:
        return None, f"its parts are as much like {best[0][1]} as {best[1][1]}"
    return best[0][1], f"its parts ({best[0][0]:.0%} alike)"


def _pins(circ, ref: str) -> list[str]:
    return [p.number for p in circ.parts[ref].comp.symbol.pins]


def _consistent(lib, des, pairs: dict[str, str]) -> bool:
    """Every library net the paired parts touch lands on one design net."""
    for n in lib.nets:
        got = set()
        for r, p in n.pins:
            if r in pairs:
                dn = des.net_of(pairs[r], p)
                if dn is not None:
                    got.add(dn.name)
        if len(got) > 1:
            return False
    return True


def notes_of(path: Path) -> dict[str, str]:
    """ref -> the comment on its part line, as written (a paste copies it)."""
    from .circuit import split_comment
    out = {}
    for l in path.read_text().splitlines():
        code, note = split_comment(l)
        w = code.split()
        if len(w) >= 2 and w[0] == "part" and note.strip("# ").strip():
            out[w[1]] = " ".join(note.strip("# ").split())
    return out


def _bypassed(rules: list) -> dict[str, set]:
    return {r.refs[0][0]: set(r.refs[1:]) for r in rules if r.verb == "bypass" and r.name != "bulk"}


def pair(lib, lib_refs: list[str], des, des_refs: list[str], evidence: tuple = ({}, {}, {}, {})) -> tuple[dict[str, str], str]:
    """library ref -> design ref, and how. Empty when nothing pairs.
    `evidence`: the library's and the design's part-line comments and
    bypass lines, which tell apart parts the nets cannot (three 10 uF caps
    on one rail: `bypass C10 U4.31` is the library's `bypass C1 U1.31`)."""
    lnote, dnote, lbyp, dbyp = evidence
    if len(des_refs) >= len(lib_refs) and all(_prefix(a) == _prefix(b) for a, b in zip(lib_refs, des_refs)):
        pairs = dict(zip(lib_refs, des_refs))
        if _consistent(lib, des, pairs):
            return pairs, "by order"
    lcsc = lambda c, r: (c.parts[r].ident.upper(), c.parts[r].value)
    cands = {L: [D for D in des_refs if _prefix(D) == _prefix(L) and lcsc(des, D) == lcsc(lib, L)
                 and _pins(des, D) == _pins(lib, L)] for L in lib_refs}
    pairs: dict[str, str] = {}

    def fits(L, D):
        for p in _pins(lib, L):
            n = lib.net_of(L, p)
            dn = des.net_of(D, p)
            if n is None:
                continue
            for r2, p2 in n.pins:
                if r2 == L or r2 not in pairs:
                    continue
                if dn is None or (pairs[r2], p2) not in dn.pins:
                    return False
        return True

    changed = True
    while changed:
        changed = False
        taken = set(pairs.values())
        viable = {L: [D for D in cands[L] if D not in taken and fits(L, D)] for L in lib_refs if L not in pairs}
        for L, v in viable.items():
            if len(v) > 1 and L in lbyp:
                want = {(pairs.get(r), p) for r, p in lbyp[L]}
                if all(r in pairs for r, _p in lbyp[L]):
                    v[:] = [D for D in v if dbyp.get(D) == want] or v
            if len(v) > 1 and lnote.get(L):
                v[:] = [D for D in v if dnote.get(D) == lnote[L]] or v
        claims = Counter(D for v in viable.values() for D in v)
        for L, v in viable.items():
            if len(v) == 1 and claims[v[0]] == 1:
                pairs[L] = v[0]
                changed = True
    return pairs, "part by part"


def _lib_net_map(lib, des, pairs: dict[str, str]) -> dict[str, str]:
    out = {}
    for n in lib.nets:
        got = {dn.name for r, p in n.pins if r in pairs for dn in [des.net_of(pairs[r], p)] if dn is not None}
        if len(got) == 1:
            out[n.name] = got.pop()
    return out


def class_lines(lib_classes_raw: list[str], net_of, d_lines: list[str]) -> tuple[list[str], list[str]]:
    """The library's `class` lines merged into the design's: (lines, notes).
    `net_of(lib net) -> design net or None`."""
    from .circuit import net_class
    d_raw = {}
    d_classed: set[str] = set()
    for l in d_lines:
        c = _code(l)
        if c.startswith("class "):
            name, _nums, nets = net_class(c.split()[1:], "design")
            d_raw.setdefault(name, c)
            d_classed |= set(nets)
    out, notes = [], []
    for raw in lib_classes_raw:
        words = raw.split()[1:]
        name, _nums, nets = net_class(words, "library")
        if not nets:
            notes.append(f"class {name}: names no nets (a board default); the design's own stands")
            continue
        head = words[:len(words) - len(nets)]
        keep, said = [], []
        for n in nets:
            if any(ch in n for ch in "*?["):
                said.append(f"{n} (a glob of the library's names)")
                continue
            dn = net_of(n)
            if dn is None:
                said.append(f"{n} (no design net)")
            elif dn in d_classed:
                said.append(f"{dn} (the design classes it)")
            else:
                keep.append(dn)
        if name in d_raw:
            dw = d_raw[name].split()[1:]
            _n, _x, dnets = net_class(dw, "design")
            head = dw[:len(dw) - len(dnets)]
        if keep:
            out.append("class " + " ".join(head + keep))
            d_classed |= set(keep)
        if said:
            notes.append(f"class {name}: left " + ", ".join(said))
    return out, notes


def _torn(r, nr, lib, des) -> str:
    """A near line whose pads are one net in the library and not in the
    design: a part the design added stands between (midi's F1 between J2's
    VBUS and D2). Said in one line; no replacement is guessed."""
    if r.verb != "near" or len(r.refs) < 2 or not all(p for _a, p in r.refs):
        return ""
    lnets = {n.name for a, p in r.refs for n in [lib.net_of(a, p)] if n is not None}
    if len(lnets) != 1 or any(lib.net_of(a, p) is None for a, p in r.refs):
        return ""
    dn = [des.net_of(a, p) for a, p in nr.refs]
    names = sorted({n.name for n in dn if n is not None})
    if len(names) == 1 and all(n is not None for n in dn):
        return ""
    if len(names) < 2:
        return f"{nr.text()} dropped: its pads are not one net in the design"
    pins = {n.name: {a for a, _p in n.pins} for n in des.nets if n.name in names}
    between = sorted(set.intersection(*pins.values()) - {a for a, _p in nr.refs})
    shown = " and ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + " and " + names[-1]
    tail = f"; {' '.join(between)} stand{'s' if len(between) == 1 else ''} between" if between else ""
    return f"{nr.text()} dropped: {shown} are not one net{tail}"


def _covered(r, d_rules: list) -> str:
    """Why a design line already says what this library line says, or ''."""
    t = r.text()
    for d in d_rules:
        if d.verb == r.verb and d.text() == t:
            return "there"
    if r.verb == "bypass":
        if any(d.verb == "bypass" and d.refs[0][0] == r.refs[0][0] for d in d_rules):
            return f"the design's own bypass {r.refs[0][0]}"
    if r.verb == "tuck":
        if any(d.verb == "tuck" and d.refs[0][0] == r.refs[0][0] for d in d_rules):
            return f"the design's own tuck {r.refs[0][0]}"
    if r.verb == "tap":
        if any(d.verb == "tap" and d.refs[0] == r.refs[0] for d in d_rules):
            return f"the design's own tap {r.refs[0][0]}.{r.refs[0][1]}"
    if r.verb == "near":
        pads = set(r.refs)
        if any(d.verb == "near" and pads <= set(d.refs) for d in d_rules):
            return "a design near line holds its pads"
    return ""


def bring(design_circuit: Path, only: list[str] | None = None, dry: bool = False, when: str | None = None) -> list[str]:
    """Bring the library lines of the design's pasted blocks; return the report."""
    from . import circuit as cf
    from .project import project
    from dataclasses import replace
    when = when or f"{datetime.now():%Y-%m-%d}"
    fetch = _fetch()
    text = design_circuit.read_text()
    d_lines = text.splitlines()
    said = cf.parse(design_circuit)
    des = cf.load(design_circuit, fetch)
    brought = marked(d_lines)
    blocks = [(n, refs) for n, refs in said.blocks if not only or n in only]
    if only:
        unknown = sorted(set(only) - {n for n, _ in said.blocks})
        if unknown:
            raise ValueError(f"the design has no block {', '.join(unknown)}; it has {', '.join(n for n, _ in said.blocks)}")
    d_lcsc = {p[0]: p[1] for p in said.parts}
    d_notes = notes_of(design_circuit)
    report: list[str] = []
    inserts: dict[str, list[str]] = {}
    d_rules = list(said.rules)
    split = None
    for name, refs in blocks:
        if name in brought:
            report.append(f"{name}: brought from {brought[name]} already (its comment is there); left")
            continue
        lib_name, how = library_of(text, name, [d_lcsc[r] for r in refs if r in d_lcsc])
        if lib_name is None:
            report.append(f"{name}: skipped, {how}")
            continue
        src = project(LIBRARY / lib_name).circuit
        lsaid = cf.parse(src)
        rules = [r for r in lsaid.rules if r.verb in BOARD_VERBS]
        lclass = [_code(l) for l in src.read_text().splitlines() if _code(l).startswith("class ")]
        if not rules and not lclass:
            report.append(f"{name}: {lib_name} ({how}) has no board lines")
            continue
        try:
            lib = cf.load(src, fetch)
        except Exception as e:
            report.append(f"{name}: skipped, {lib_name} does not load ({e})")
            continue
        lib_refs = [p[0] for p in lsaid.parts]
        pairs, by = pair(lib, lib_refs, des, refs, (notes_of(src), d_notes, _bypassed(lsaid.rules), _bypassed(said.rules)))
        if not pairs:
            report.append(f"{name}: skipped, no part of {lib_name} ({how}) pairs with {' '.join(refs)}")
            continue
        # a split part's bare ref (tuck U1 over U1A..U1D) follows its units
        if split is None:
            from . import library
            split = library.units().split_ref
        whole = {split(a)[0]: split(b)[0] for a, b in pairs.items() if split(a)[1] and split(b)[1]}
        rmap = {**whole, **pairs}
        nmap = _lib_net_map(lib, des, pairs)
        unpaired = [r for r in lib_refs if r not in pairs]
        swapped = [f"{pairs[r]} is {des.parts[pairs[r]].ident} where {lib_name}'s {r} is {lib.parts[r].ident}"
                   for r in pairs if des.parts[pairs[r]].ident.upper() != lib.parts[r].ident.upper()]
        head = f"{name}: from {lib_name} ({how}), paired {by}: " + ", ".join(f"{a}={b}" for a, b in pairs.items())
        report.append(head)
        if unpaired:
            report.append(f"  {lib_name}'s {' '.join(unpaired)} pair with nothing in {name}")
        report += [f"  {s}" for s in swapped]
        out, dropped, left = [], [], []
        own = set(refs)
        put_hand = any(d.verb == "put" and any(a in own for a, _ in d.refs) for d in d_rules)
        for r in rules:
            if r.verb == "put" and put_hand:
                left.append(f"{r.text()} (the design has its own put record for {name})")
                continue
            gone = [a for a, _ in r.refs if a not in rmap]
            if gone:
                dropped.append(f"{r.text()} (no {', '.join(sorted(set(gone)))})")
                continue
            if r.net and r.net not in nmap:
                dropped.append(f"{r.text()} (no net for {r.net})")
                continue
            nr = replace(r, refs=[(rmap[a], b) for a, b in r.refs], net=nmap.get(r.net, "") if r.net else "")
            torn = _torn(r, nr, lib, des)
            if torn:
                report.append(f"  {torn}")
                continue
            why = _covered(nr, d_rules)
            if why == "there":
                left.append(f"{nr.text()} (there)")
                continue
            if why:
                left.append(f"{nr.text()} ({why})")
                continue
            out.append(nr.text())
        cl, cnotes = class_lines(lclass, lambda n: nmap.get(n), d_lines + [l for v in inserts.values() for l in v])
        out += cl
        n_by = Counter(l.split()[0] for l in out)
        report.append("  brings " + (", ".join(f"{k} {v}" for k, v in sorted(n_by.items())) or "nothing new"))
        report += [f"  dropped: {d}" for d in dropped]
        there = [x for x in left if x.endswith("(there)")]
        if there:
            report.append(f"  already there: {len(there)}")
        report += [f"  left: {x}" for x in left if not x.endswith("(there)")]
        report += [f"  {c}" for c in cnotes]
        if out:
            inserts[name] = [MARK.format(lib=lib_name, name=name, when=when)] + out
    if not inserts:
        report.append("nothing to write")
        return report
    new, refused = _checked(design_circuit, d_lines, inserts, fetch)
    report += [f"refused by the reader, dropped: {x}" for x in refused]
    if dry:
        report.append("dry: nothing written")
        return report
    design_circuit.write_text("\n".join(new) + "\n")
    report.append(f"wrote {design_circuit}")
    return report


def _compose(d_lines: list[str], inserts: dict[str, list[str]]) -> list[str]:
    out = []
    for l in d_lines:
        out.append(l)
        c = _code(l).split()
        if len(c) >= 2 and c[0] == "block" and c[1] in inserts:
            out += inserts[c[1]]
    return out


def _checked(design_circuit: Path, d_lines: list[str], inserts: dict[str, list[str]], fetch) -> tuple[list[str], list[str]]:
    """The composed file, with every line the circuit file's reader refuses
    taken out (a bypass whose cap is not on the pin's rail in this design)."""
    import tempfile
    from . import circuit as cf
    refused = []
    for _ in range(200):
        new = _compose(d_lines, inserts)
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / design_circuit.name
            p.write_text("\n".join(new) + "\n")
            try:
                cf.load(p, fetch)
                return new, refused
            except ValueError as e:
                m = re.match(rf"{re.escape(str(p))}:(\d+): (.*)", str(e))
                if not m:
                    raise ValueError(f"the design with the brought lines does not load: {e}")
                bad = new[int(m.group(1)) - 1]
                for k, v in inserts.items():
                    if bad in v[1:]:
                        v.remove(bad)
                        refused.append(f"{bad} ({m.group(2)})")
                        if len(v) == 1:
                            del inserts[k]
                        break
                else:
                    raise ValueError(f"the design does not load: {e}")
    raise ValueError("too many refused lines")
