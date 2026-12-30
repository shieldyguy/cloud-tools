# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch rename: one net's name, in every file that carries it.

    sch rename FOLDER N$0 SW

A net's name lives in three places -- the circuit file's `net` line, the
labels drawn on the sheet, and the `net` key on every wire and port in
layout.json -- and a hand edit to one of them strands the other two. The
sheet keeps its wires and a rebuild draws them onto a net nobody named,
which is how a rename cost a round trip. All three or none.

Renaming onto a name the design already uses would join two nets, so
that is refused rather than done.

    sch rename FOLDER --ref J6 J1 U12 U1

A part's refdes, the same way: the circuit file's part, net, bypass, face
and block lines, layout.json, and the review record. The sheet is left to
the next build, which writes it from layout.json with nothing moved; a
design of KiCad pages (sch adopt) has no build that draws them, so every
page takes the new reference itself. A ref
the design keeps is refused as a NEW; the files as they were go to
build/sch/before-rename/, and the report ends next: and undo:.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# a name a CAD gave a net nobody named: N$0 and Net_9,
# KiCad's Net-(R1-Pad1). A plucked block arrives wearing these.
UNNAMED = re.compile(r"^(N\$\d+|Net[_ ]?\d+|Net-\(.*\))$")

# a net's name as `sch rename` writes it: what a circuit line reads as one word (a # inside a
# word is the word's, circuit.split_comment) and KiCad draws as it is, ~{RESET} with its overbar
NET_FIRST = re.compile(r"[A-Za-z_+~]")
NET_CHAR = re.compile(r"[A-Za-z0-9_+.#{}~-]")
NET_NAME = re.compile(r"[A-Za-z_+~][A-Za-z0-9_+.#{}~-]*")


def _body(line: str) -> str:
    from .circuit import split_comment
    return split_comment(line)[0]


def _split(line: str) -> tuple[str, str]:
    """(body, the comment with its line end): a # inside a word (RESET#) is the word's."""
    from .circuit import split_comment
    end = line[len(line.rstrip("\r\n")):]
    b, c = split_comment(line[:len(line) - len(end)])
    gap = line[len(b):len(line) - len(end) - len(c)]
    return b, gap + c + end


def unnamed_nets(circuit: Path) -> list[str]:
    """The nets in this circuit file that carry no name of their own."""
    out = []
    for line in circuit.read_text().splitlines():
        w = _body(line).split()
        if len(w) > 1 and w[0] == "net" and UNNAMED.match(w[1]):
            out.append(w[1])
    return out


def _circuit(text: str, old: str, new: str) -> tuple[str, int]:
    """`net OLD`, `flag OLD`, `label OLD TEXT`, `drops OLD on ...`, `rail OLD on ...` and OLD
    inside a `power` or `joined` line. A net name is a whole word on those lines and
    nowhere else in the file, so nothing else is touched -- a comment that
    mentions the old name keeps it, and reads as the history it is."""
    n = 0
    out = []
    for line in text.splitlines(keepends=True):
        body, comment = _split(line); sep = ""
        w = body.split()
        if w and w[0] in ("net", "flag", "label", "drops", "rail") and len(w) > 1 and w[1] == old:
            body = body.replace(old, new, 1)
            n += 1
        elif w and w[0] in ("power", "joined") and old in w[1:]:
            body = re.sub(rf"(?<=\s){re.escape(old)}(?=\s|$)", new, body)
            n += 1
        out.append(body + sep + comment)
    return "".join(out), n


def _sheet(text: str, old: str, new: str) -> tuple[str, int]:
    """Every label drawn with this name. A label's text is the first
    string of the node, so the name is matched there and not in a
    property or a UUID."""
    pat = re.compile(r'(\((?:global_|hierarchical_)?label\s+")' + re.escape(old) + r'(")')
    return pat.subn(rf"\1{new}\2", text)


def _layout(data: dict, old: str, new: str) -> int:
    """The `net` key on every wire and port. layout.json is what a build
    replays, so a wire left on the old name is a wire the build redraws."""
    n = 0
    for key in ("wires", "ports", "pinned_ports"):
        for item in data.get(key) or []:
            if item.get("net") == old:
                item["net"] = new
                n += 1
    return n


def rename(circuit: Path, sheets: list[Path], layout: Path, old: str, new: str) -> list[str]:
    """Returns the report. Nothing is written unless every file can be."""
    if old == new:
        raise ValueError(f"{old} is already its name")
    if not NET_NAME.fullmatch(new):
        bad = sorted({ch for ch in new[1:] if not NET_CHAR.fullmatch(ch)} | ({new[0]} if new and not NET_FIRST.fullmatch(new[0]) else set()))
        raise ValueError(f"{new!r}: a net name starts with a letter, _, + or KiCad's ~{{ overbar and carries "
                         f"letters, digits and _ + . - # ~ {{ }} only, no space or / (KiCad reads / as a hierarchy "
                         f"separator); refused: {' '.join(repr(c) for c in bad) or 'its form'}")
    text = circuit.read_text()
    taken = {w[1] for w in (_body(l).split() for l in text.splitlines()) if len(w) > 1 and w[0] == "net"}
    if new in taken:
        raise ValueError(f"the design already has a net {new}: renaming {old} onto it would join two nets")
    if old not in taken:
        raise ValueError(f"no net {old} in {circuit.name}; it has {', '.join(sorted(taken))}")

    circ_text, hits = _circuit(text, old, new)
    plan: list[tuple[Path, str]] = [(circuit, circ_text)]
    report = [f"{circuit.name}: {hits} line(s)"]
    for sh in sheets:
        if not sh.is_file():
            continue
        sh_text, k = _sheet(sh.read_text(encoding="utf-8"), old, new)
        plan.append((sh, sh_text))
        report.append(f"{sh.parent.name}/{sh.name}: {k} label(s)" + ("" if k else " -- the net is drawn without one"))
    data = None
    if layout.is_file():
        data = json.loads(layout.read_text())
        k = _layout(data, old, new)
        report.append(f"{layout.name}: {k} wire(s) and port(s)")

    for path, body in plan:
        path.write_text(body, encoding="utf-8")
    if data is not None:
        layout.write_text(json.dumps(data, indent=1))

    # The sheet and the circuit file both changed, so the sync record has to
    # say so or the next pull reads a conflict and offers to let one of them
    # win. They did not diverge: a rename writes the same name into both.
    if layout.is_file():
        from . import sync
        for sh, _ in plan[1:]:
            sync.record(layout, sh, circuit)
        report.append("both files re-recorded as agreeing, so the next pull is not a conflict")
    return [f"{old} -> {new}"] + report


# ---------------------------------------------------------------- refs

def _ref_pat(pairs: dict[str, str]) -> re.Pattern:
    """A ref as a whole token: R21 alone, R21.2 at a pin, U12A a unit of
    U12 -- never the R21 inside R210 or a net called USB_R21."""
    alts = "|".join(re.escape(o) for o in sorted(pairs, key=len, reverse=True))
    return re.compile(rf"(?<![\w$.+/-])({alts})([A-Z]?)(?=[.\s,;:)]|$)")


def _swap(pat: re.Pattern, pairs: dict[str, str], text: str) -> tuple[str, int]:
    return pat.subn(lambda m: pairs[m.group(1)] + m.group(2), text)


def _circuit_refs(text: str, pat: re.Pattern, pairs: dict[str, str]) -> tuple[str, int]:
    """Every line's body, comments left as history. A net's own name (the
    word after net, flag, drops, rail, and a power line) is a name, not a
    ref, and is left alone."""
    n = 0
    out = []
    for line in text.splitlines(keepends=True):
        body, comment = _split(line); sep = ""
        w = body.split()
        if w and w[0] in ("power", "joined"):
            out.append(line); continue
        if w and w[0] in ("net", "flag", "drops", "rail") and len(w) > 1:
            head, name, rest = body.partition(w[1])
            rest, k = _swap(pat, pairs, rest)
            body = head + name + rest
        else:
            body, k = _swap(pat, pairs, body)
        n += k
        out.append(body + sep + comment)
    return "".join(out), n


def _layout_refs(data: dict, pairs: dict[str, str]) -> int:
    """placements, adopted, drawn and folds by key; blocks by member; ports and
    pinned ports by their pin; wires by a pin or port end. An adopted
    part's `ref` is the block sheet's own and stays."""
    def r(x):
        if isinstance(x, str):
            for old, new in pairs.items():
                if x == old or (x[:-1] == old and x[-1:].isupper() and x[-1:].isalpha() and len(x) == len(old) + 1):
                    return new + x[len(old):]
        return x
    n = 0
    for key in ("placements", "adopted", "drawn"):
        d = data.get(key) or {}
        for k in list(d):
            if r(k) != k:
                d[r(k)] = d.pop(k); n += 1
    for h, f in (data.get("folds") or {}).items():
        for k in list(f):
            if r(k) != k:
                f[r(k)] = f.pop(k); n += 1
    for name, members in (data.get("blocks") or {}).items():
        new = [r(m) for m in members]
        n += sum(a != b for a, b in zip(members, new)); data["blocks"][name] = new
    for key in ("ports", "pinned_ports", "flags"):
        for p in data.get(key) or []:
            if isinstance(p, dict) and isinstance(p.get("pin"), list) and p["pin"] and r(p["pin"][0]) != p["pin"][0]:
                p["pin"][0] = r(p["pin"][0]); n += 1
    for w in data.get("wires") or []:
        for e in ("end1", "end2"):
            end = w.get(e)
            if isinstance(end, list) and len(end) > 1 and end[0] in ("pin", "port") and r(end[1]) != end[1]:
                end[1] = r(end[1]); n += 1
    return n


def rename_refs(circuit: Path, layout: Path, work: Path, pairs: list[tuple[str, str]]) -> list[str]:
    """sch rename DESIGN --ref OLD NEW ...: each part's refdes in the
    circuit file, layout.json and the review record, as one step. The
    sheet is not edited: the next build writes it from layout.json with
    the new refs and nothing moved. Refused, nothing written, when a NEW
    is a ref the design keeps or an OLD is not a part of it. Returns the
    report; the before-copies go to build/sch/before-rename/."""
    import shutil
    m = dict(pairs)
    if len(m) != len(pairs) or len(set(m.values())) != len(m):
        raise ValueError("each ref renamed once, each onto a ref of its own")
    for new in m.values():
        if not re.fullmatch(r"[A-Za-z]+\d+", new):
            raise ValueError(f"{new!r}: a ref is letters then a number (R1, U12)")
    text = circuit.read_text()
    refs = set()
    for l in text.splitlines():
        w = l.split("#")[0].split()
        if len(w) > 1 and w[0] == "part":
            refs.add(re.sub(r"(?<=\d)[A-Z]$", "", w[1]))
    data = json.loads(layout.read_text()) if layout.is_file() else None
    drawn = {re.sub(r"(?<=\d)[A-Z]$", "", k) for k in (data or {}).get("placements", {})}
    gone = [o for o in m if o not in refs]
    if gone:
        raise ValueError(f"no part {', '.join(gone)} in {circuit.name}")
    kept = (refs | drawn) - set(m)
    taken = [n for n in m.values() if n in kept]
    if taken:
        raise ValueError(f"the design already has {', '.join(taken)}; renaming onto it would make two parts one")
    pat = _ref_pat(m)
    circ_text, hits = _circuit_refs(text, pat, m)
    reviews = [p for p in (work / "review.txt", work / "review-rounds.json") if p.is_file()]
    review_text = {p: _swap(pat, m, p.read_text(encoding="utf-8")) for p in reviews}
    k = _layout_refs(data, m) if data is not None else 0

    keep = work / "before-rename"
    keep.mkdir(parents=True, exist_ok=True)
    saved = [circuit] + ([layout] if layout.is_file() else []) + reviews
    for p in saved:
        shutil.copy2(p, keep / p.name)
    circuit.write_text(circ_text)
    if data is not None:
        layout.write_text(json.dumps(data, indent=1))
    for p, (body, _n) in review_text.items():
        p.write_text(body, encoding="utf-8")
    report = [", ".join(f"{o} -> {n}" for o, n in pairs),
              f"{circuit.name}: {hits} ref(s)",
              f"{layout.name}: {k} record(s)"]
    report += [f"{p.name}: {n} mention(s)" for p, (_b, n) in review_text.items()]
    report.append("the sheet is not edited: the next build writes it from layout.json")
    report.append(f"next: sch build {circuit} --for kicad")
    report.append("undo: " + "; ".join(f"cp {keep / p.name} {p}" for p in saved))
    return report


def rename_refs_pages(sheets: list[Path], pairs: list[tuple[str, str]], keep: Path) -> list[str]:
    """The pages of an adopted design: each symbol's Reference property and
    its instance reference, OLD to NEW, nothing else on the sheet touched.
    The pages as they were go to `keep`. Returns the report lines."""
    import shutil
    m = dict(pairs)
    pat = re.compile(r'(\(property\s+"Reference"\s+"|\(reference\s+")(' + "|".join(re.escape(o) for o in m) + r')(")')
    out = []
    for sh in sheets:
        text = sh.read_text(encoding="utf-8")
        new, k = pat.subn(lambda g: g.group(1) + m[g.group(2)] + g.group(3), text)
        if k:
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sh, keep / sh.name)
            sh.write_text(new, encoding="utf-8")
            out.append(f"{sh.name}: {k} reference(s)")
    return out


def rename_design(root: Path, new: str) -> list[str]:
    """The design called by the stem of docs/OLD.txt takes the name NEW
    everywhere a name lives: the circuit file and its title line, every file
    under the design folder whose name starts with OLD (kicad/OLD.kicad_*,
    OLD.pdf, OLD-bom.xlsx, build copies), the file references inside the
    KiCad project, sheet and board ("OLD.kicad_sch", "OLD.kicad_pcb", the
    quoted bare name), the review records (`board OLD HASH`, `copper OLD HASH`,
    so the signatures stand), and the dated folder when it ends in -OLD. fab/
    is left for `pcb fab` to rewrite. Refused when NEW is not a plain lower-case
    word with digits and hyphens, or a file with the new name is already there.
    Returns the lines of what moved; the last names the next steps."""
    import os
    import shutil
    from . import project as pjm
    pj = pjm.project(root)
    old, root = pj.name, pj.root
    if not re.fullmatch(r"[a-z][a-z0-9-]*", new):
        raise ValueError(f"a design name is a plain word: lower-case letters, digits, hyphens; not {new!r}")
    if new == old:
        raise ValueError(f"the design is already called {old}")
    moves: list[tuple[Path, Path]] = []
    for f in sorted(root.rglob("*")):
        if not f.is_file() or "fab" in f.relative_to(root).parts[:1]:
            continue
        if f.name == old or f.name.startswith(old + ".") or f.name.startswith(old + "-"):
            moves.append((f, f.with_name(new + f.name[len(old):])))
    for src, dst in moves:
        if dst.exists():
            raise ValueError(f"{dst.relative_to(root)} is already there; nothing renamed")
    out = []
    for src, dst in moves:
        src.rename(dst)
        out.append(f"{src.relative_to(root)} -> {dst.relative_to(root)}")
    # inside the files: the circuit's title, KiCad's file references and bare name, the review records
    circuit = root / "docs" / f"{new}.txt"
    if circuit.exists():
        lines = circuit.read_text(encoding="utf-8").splitlines(keepends=True)
        for i, l in enumerate(lines):
            if l.startswith("title "):
                words = l[6:].split(None, 1)
                if words and words[0].lower() == old.lower():
                    lines[i] = "title " + new + (" " + words[1] if len(words) > 1 else "\n")
                    out.append(f"docs/{new}.txt: title {words[0]} -> {new}")
                break
        circuit.write_text("".join(lines), encoding="utf-8")
    n_in = 0
    for f in root.rglob("*"):
        if not f.is_file() or "fab" in f.relative_to(root).parts[:1]:
            continue
        if f.suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb", ".kicad_prl", ".kicad_dru") or f.name == "review.txt":
            try:
                t = f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            t2 = t
            for suf in (".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_prl", ".kicad_dru"):
                t2 = t2.replace(f'"{old}{suf}"', f'"{new}{suf}"').replace(f"{old}{suf}", f"{new}{suf}") if f.suffix == ".kicad_pro" \
                    else t2.replace(f'"{old}{suf}"', f'"{new}{suf}"')
            t2 = t2.replace(f'"{old}"', f'"{new}"')
            if f.name == "review.txt":
                t2 = re.sub(rf"^(board|copper) {re.escape(old)} ", rf"\1 {new} ", t2, flags=re.M)
            if t2 != t:
                f.write_text(t2, encoding="utf-8")
                n_in += 1
    out.append(f"{n_in} file(s) rewritten inside: KiCad's references to the sheet and board, the quoted name, the review records")
    # the sheet's filed answers: each tile was hashed with the old name in its corner caption;
    # re-key to the caption-less hash the next build will print, so no tile goes stale for a word
    rv = root / "build" / "sch" / "review.txt"
    tiles = root / "build" / "sch" / "tiles"
    if rv.exists() and tiles.is_dir():
        from . import review as RV
        t = rv.read_text(encoding="utf-8"); n_keys = 0
        for svg in sorted(tiles.glob("*.svg")):
            text = svg.read_text()
            h_old = RV.named_hash(svg, text)
            h_new = RV.tile_hash(svg)
            if h_old != h_new and h_old in t:
                t = t.replace(h_old, h_new); n_keys += 1
        if n_keys:
            rv.write_text(t, encoding="utf-8")
            out.append(f"build/sch/review.txt: {n_keys} tile answer(s) re-keyed to the hash without the name caption")
    if root.name.endswith("-" + old):
        newroot = root.with_name(root.name[: -len(old)] + new)
        if newroot.exists():
            out.append(f"folder {root.name}: {newroot.name} is already there, left as is")
        else:
            root.rename(newroot)
            out.append(f"folder {root.name} -> {newroot.name}")
            root = newroot
    out.append(f"next: ~/tools/designs line, sch build {root}/docs/{new}.txt --for kicad (the PDF and BOM take the name), "
               f"pcb silk {root}/kicad/{new}.kicad_pcb --name {new}, pcb fab; the folder above the design and the BRIEF's prose are yours")
    return out
