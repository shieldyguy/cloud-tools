# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The sheet and the circuit file are two copies of one netlist, and
either can be edited: the circuit file by hand or by an agent, the
sheet in KiCad. A sheet once carried a PDF and a BOM from
one copy and a drawing that was the other, and whichever a tool took
for the truth would have wrecked the rest.

So every build and every pull records what both looked like when they
last agreed (`synced` in layout.json: a hash of each file). A build
finds the sheet changed since -- KiCad saved it -- and refuses to
draw over it until it is pulled. A pull finds the circuit file changed
since, and the sheet too, and refuses to overwrite either side's edits
until someone says which wins. One side changed is the normal case and
goes through.

`pull` writes the sheet's parts and nets into the circuit file in
place: a line whose part or net still matches is left as written,
comments and all; one that differs is rewritten; parts and nets the
sheet no longer has are dropped, new ones appended.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
from pathlib import Path

from . import sheet as sh
from . import values


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else None


def _key(sheet: Path) -> str:
    """The folder a sheet sits in plus its name, so build/sch's copy and
    kicad's are different entries in one record."""
    return f"{sheet.parent.name}/{sheet.name}"



def record(layout_path: Path, sheet: Path, circuit: Path) -> None:
    """Both files agree now: remember what they look like. One hash per
    sheet file, by name, since every target is live: an editor's
    build must not be refused because the KiCad sheet was the one pulled."""
    data = json.loads(layout_path.read_text()) if layout_path.exists() else {"placements": {}, "blocks": {}, "pinned_ports": [], "wires": []}
    old = data.get("synced") or {}
    sheets = dict(old.get("sheets") or {})
    # keyed by the folder it sits in as well as its name: the staged copy in
    # build/sch and the promoted one in kicad/ share a filename, so a single
    # name key holds one hash for two different files and a build that
    # promotes nothing makes the next one read its own state as an edit.
    # The bare name is still written for readers older than this.
    sheets[_key(sheet)] = sha(sheet)
    sheets[sheet.name] = sha(sheet)
    from .circuit import netlist_sha
    try:
        netlist = netlist_sha(circuit) if circuit.exists() else None
    except Exception:
        netlist = None
    data["synced"] = {"sheets": sheets, "circuit": sha(circuit), "netlist": netlist, "when": datetime.datetime.now().isoformat(timespec="seconds")}
    if circuit.exists() and not data.get("circuit"):
        data["circuit"] = str(circuit.resolve())
    layout_path.parent.mkdir(parents=True, exist_ok=True)
    layout_path.write_text(json.dumps(data, indent=1))


def _circuit_changed(circuit: Path, rec: dict) -> bool:
    """The circuit file against the record. A record written while the
    circuit file was not where the verb looked holds no hash for it, and
    every comparison then said "changed": a client board's pull refused on a
    conflict nobody had made. With no hash, the file's own time
    against the record's says it."""
    if rec.get("circuit"):
        return sha(circuit) != rec["circuit"]
    if not circuit.exists():
        return False
    try:
        when = datetime.datetime.fromisoformat(rec.get("when", "")).timestamp()
    except ValueError:
        return True
    return circuit.stat().st_mtime > when + 2


def state(layout_path: Path, sheet: Path, circuit: Path) -> tuple[bool | None, bool | None]:
    """(sheet changed, circuit changed) since the last record; None for
    both when there is no record to compare against."""
    if not layout_path.exists():
        return None, None
    rec = json.loads(layout_path.read_text()).get("synced")
    if not rec:
        return None, None
    sheets = rec.get("sheets") or {}
    if _key(sheet) in sheets:                     # folder and name: this exact file
        return sha(sheet) != sheets[_key(sheet)], _circuit_changed(circuit, rec)
    if sheet.name in sheets:
        # A bare name once meant "the sheet", when there was one. Now that the
        # record also carries folder keys, a bare-name hit for a file with no
        # folder key of its own is a hash belonging to some other copy, and
        # comparing against it says nothing -- which is how a never-promoted
        # sheet read as edited. Unknown is the honest answer.
        if any("/" in k for k in sheets):
            # unknown, unless it is byte for byte a copy the record holds (a
            # promoted sheet is the staged one, copied): a match proves it
            # unchanged, as the legacy hash below does
            return (False if sha(sheet) in set(sheets.values()) else None), _circuit_changed(circuit, rec)
        return sha(sheet) != sheets[sheet.name], _circuit_changed(circuit, rec)
    # a record from holds one hash and no name: a match proves this
    # sheet unchanged, a mismatch proves nothing about a sheet it may never have seen
    legacy = rec.get("sheet")
    return (False if legacy and sha(sheet) == legacy else None), _circuit_changed(circuit, rec)


# ---------------------------------------------------------------- circuit file from the sheet

_PART = re.compile(r"^(\s*)part\s+(\S+)\s+(\S+)(.*)$", re.I)


def _split_comment(raw: str) -> tuple[str, str]:
    """circuit.py's rule: a # inside a word is the word's. Split at any #,
    `flag CS# in` read as a flag on CS and the pull added a second."""
    from .circuit import split_comment
    return split_comment(raw)


def _pin_line(name: str, pins: list[tuple[str, str]]) -> str:
    def k(p):
        return (*sh.ref_key(p[0]), int(p[1]) if p[1].isdigit() else 10 ** 6, p[1])
    return f"net {name} " + " ".join(f"{r}.{n}" for r, n in sorted(set(pins), key=k))


_FLAG = re.compile(r"^(\s*)flag\s+(\S+)\s*(.*)$", re.I)


def _flag_lines(lines: list[str], flags: dict) -> tuple[list[str], list[str]]:
    """Bring the `flag` lines up to what the sheet declares. A terminal is
    a global label the person gave a direction or a Note; the sheet wins on
    both, but only where it says something -- a label with no Note field
    leaves the caption alone rather than erasing it, which is what every
    sheet drawn before notes existed looks like.

    A flag line is never dropped. Losing a terminal is rare and the cost of
    guessing wrong is a block whose published interface quietly shrank."""
    import shlex
    notes: list[str] = []
    out = list(lines)
    seen: set[str] = set()
    last = -1
    for i, raw in enumerate(out):
        if raw is None:
            continue
        body, comment = _split_comment(raw)
        m = _FLAG.match(body)
        if not m:
            continue
        last = i
        indent, net, rest = m.groups()
        if net not in flags:
            continue
        seen.add(net)
        if re.search(r"(?:^|\s)block=\S", rest):
            continue        # a pasted block's own terminal (sch paste): its library's words, not the sheet's
        try:
            words = shlex.split(rest)
        except ValueError:
            words = rest.split()
        old_dir = words[0].lower() if words and words[0].lower() in ("in", "out", "inout") else ""
        old_cap = " ".join(words[1:] if old_dir else words)
        new_dir, new_cap = flags[net]
        new_dir = new_dir or old_dir
        new_cap = new_cap or old_cap
        line = f"{indent}flag {net}" + (f" {new_dir}" if new_dir else "") + (f" {_q(new_cap)}" if new_cap else "")
        if line == body.rstrip():
            continue                                   # same words, same quoting: leave the line alone
        out[i] = line + (("  " + comment) if comment else "")
        what = []
        if new_dir != old_dir:
            what.append(f"{old_dir or '(none)'} -> {new_dir}")
        if new_cap != old_cap:
            what.append("note from the sheet")
        notes.append(f"flag {net}: " + (", ".join(what) if what else "rewritten in the file's own quoting"))
    added = [n for n in sorted(flags) if n not in seen]
    at = last + 1 if last >= 0 else len(out)
    for j, net in enumerate(added):
        d, cap = flags[net]
        out.insert(at + j, f"flag {net}" + (f" {d}" if d else "") + (f" {_q(cap)}" if cap else ""))
        notes.append(f"flag {net}: new on the sheet; flag line added")
    return out, notes


def write_circuit(circuit_path: Path, view, name: str, sheet_name: str = "", blocks: dict | None = None,
                  flags: dict | None = None, pages: dict | None = None) -> list[str]:
    """Bring circuit_path up to what the sheet says. Returns the notes:
    every part or net rewritten, dropped, or added. A missing file is
    written whole. `view` is the sheet's reader, with parts(), nets()
    and pin_map() (kicad_in.SheetView).
    `blocks` is ref -> block name for parts whose block the sheet states
    (a Block property); each such part is put in that block's line and
    taken out of any other. A part in no line and in no `blocks` entry is
    joined to the one block its non-power nets reach, when there is one.

    Every line the sheet does not draw is kept as written, in place:
    title, plan, comments, class, needs, show, devboard, reference, label, and the
    rule verbs (circuit.RULES; one naming a part or net the sheet dropped
    loses that name, or goes when nothing is left). What the sheet says is
    regenerated, and only where it disagrees:
      part   the value is the filed part's (a bare `label=RATE` gains 10kΩ);
             kind= side= pn= dnp holes and the comment are kept
      net    a net whose pins changed is one line again, its comment and
             any continuation lines gone; a net the sheet lacks is dropped
      power  the sheet's set, one line, its comment gone
      block  members as the sheet's Block properties say; a new block's
             line goes at the end of the file
      flag   direction and note from the sheet; never dropped
      page   the project's pages, where the first page line stood"""
    parts = view.parts()
    nets = view.nets()
    pin_map = view.pin_map()
    kinds = _kinds(pin_map, parts, nets)
    notes: list[str] = []
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    src = sheet_name or f"{name}.kicad_sch"
    if not circuit_path.exists():
        lines = [f"title {name}", f"# pulled from {src} by sch pull, {stamp}", ""]
        for ref, sp in sorted(parts.items(), key=sh.ref_key):
            lines.append(_part_line(sp, kinds.get(ref, "")))
            _, _, vnote = _filed_value(sp, ref)
            if vnote:
                notes.append(vnote)
        lines.append("")
        for nname, pins, _ in nets:
            if pins:
                lines.append(_pin_line(nname, pins))
        power = [n for n, _, p in nets if p]
        if power:
            lines += ["", "power " + " ".join(power)]
        lines += ["", f"plan drawn by hand in the editor; pulled by sch pull {stamp}. The plan is not written yet."]
        circuit_path.parent.mkdir(parents=True, exist_ok=True)
        circuit_path.write_text("\n".join(lines) + "\n")
        for ref, sp in parts.items():
            if not sp.lcsc and " " in sp.mpn:
                notes.append(f"{ref}: no LCSC id on the sheet and the MPN has a space ({sp.mpn}); the part line will not parse as written")
        notes.append(f"wrote {circuit_path}: {len(parts)} parts, {sum(1 for _, p, _ in nets if p)} nets, {len(power)} power")
        return notes

    lines = circuit_path.read_text().splitlines()
    out: list[str | None] = list(lines)
    # -- parts: rewrite the line when its part or value changed
    seen_parts: set[str] = set()
    last_part = -1
    for i, raw in enumerate(lines):
        body, comment = _split_comment(raw)
        m = _PART.match(body)
        if not m:
            continue
        indent, ref, ident, rest = m.groups()
        last_part = i
        sp = parts.get(ref)
        if sp is None:
            out[i] = None
            notes.append(f"{ref}: not on the sheet; part line dropped")
            continue
        seen_parts.add(ref)
        import shlex
        try:
            words = shlex.split(rest)
        except ValueError:
            words = rest.split()
        kept_words = ("dnp", "holes")             # attributes the sheet does not carry: kept as written
        kind = [w for w in words if w.startswith(("kind=", "side=", "pn=")) or w.lower() in kept_words]
        old_label = next((w[6:] for w in words if w.startswith("label=")), "")
        value = " ".join(w for w in words if not (w.startswith(("kind=", "side=", "label=", "pn=")) or w.lower() in kept_words))
        same_ident = ident.upper() in {sp.lcsc.upper(), sp.mpn.upper()} - {""}
        if not same_ident:
            # a plucked sheet carries the MPN and nothing else; the circuit
            # file carrying that part's LCSC id is not a disagreement
            from . import library
            same_ident = library.same_part(ident, sp.mpn) or library.same_part(ident, sp.lcsc)
        filed, label, vnote = _filed_value(sp, ref)
        if vnote:
            notes.append(vnote)
        if same_ident and (value == filed or (value and values.same(value, filed))) and old_label == label:
            continue
        # `label=33uF` on a part whose filed value is 33uF says what the sheet says: left as written
        # (C11 and C18 on a client board, rewritten to a bare value for nothing)
        if same_ident and not value and not label and old_label and filed and values.same(old_label.strip('"'), filed):
            continue
        from . import library as _lib
        new_ident = ident if same_ident else _lib.one_word(sp.ident)
        line = f"{indent}part {ref} {new_ident}" + (f" {filed}" if filed else "") + (f" label={_q(label)}" if label else "") + ("".join(" " + k for k in kind))
        out[i] = line + (("  " + comment) if comment else "")
        what = [] if same_ident else [f"{ident} -> {new_ident}"]
        if value != sp.value:
            what.append(f"value {value or '(none)'} -> {sp.value or '(none)'}")
        notes.append(f"{ref}: " + ", ".join(what))
    added = [sp for ref, sp in sorted(parts.items(), key=sh.ref_key) if ref not in seen_parts]
    if added:
        at = last_part + 1 if last_part >= 0 else len(out)
        for j, sp in enumerate(added):
            out.insert(at + j, _part_line(sp, kinds.get(sp.ref, "")))
            notes.append(f"{sp.ref}: new on the sheet; part line added ({sp.ident}{' ' + sp.value if sp.value else ''})")
    # -- nets: a net whose pins still match keeps its lines; otherwise one regenerated line
    lines2 = [l for l in out if l is not None]
    net_lines: dict[str, list[int]] = {}
    file_pins: dict[str, set[tuple[str, str]]] = {}
    last_net = -1
    for i, raw in enumerate(lines2):
        body, _ = _split_comment(raw)
        w = body.split()
        if len(w) >= 2 and w[0].lower() == "net":
            nname = sh.net_name(w[1])
            net_lines.setdefault(nname, []).append(i)
            last_net = i
            for tok in w[2:]:
                ref, _, pin = tok.partition(".")
                file_pins.setdefault(nname, set()).add((ref, _resolve(pin_map, ref, pin)))
    sheet_pins = _keep_unnamed(nets, file_pins)
    out2: list[str | None] = list(lines2)
    for nname, idxs in net_lines.items():
        want = sheet_pins.get(nname)
        if want is None:
            for i in idxs:
                out2[i] = None
            notes.append(f"net {nname}: not on the sheet; dropped")
        elif want != file_pins[nname]:
            for i in idxs[1:]:
                out2[i] = None
            out2[idxs[0]] = _pin_line(nname, sorted(want))
            gone = sorted(f"{r}.{p}" for r, p in file_pins[nname] - want)
            new = sorted(f"{r}.{p}" for r, p in want - file_pins[nname])
            notes.append(f"net {nname}: " + "; ".join(x for x in [f"+{' '.join(new)}" if new else "", f"-{' '.join(gone)}" if gone else ""] if x))
    new_nets = [(n, sorted(p)) for n, p in sheet_pins.items() if n not in net_lines]
    if new_nets:
        at = last_net + 1 if last_net >= 0 else len(out2)
        for j, (n, p) in enumerate(new_nets):
            out2.insert(at + j, _pin_line(n, p))
            notes.append(f"net {n}: new on the sheet; added")
    # -- power: exactly the nets the sheet draws with a VCC or GND port
    lines3 = [l for l in out2 if l is not None]
    want_power = [n for n, p, pw in nets if pw and p]
    file_power: list[str] = []
    power_idx = []
    for i, raw in enumerate(lines3):
        body, _ = _split_comment(raw)
        w = body.split()
        if w and w[0].lower() == "power":
            power_idx.append(i)
            file_power += w[1:]
    if set(file_power) != set(want_power):
        for i in power_idx[1:]:
            lines3[i] = None
        line = "power " + " ".join(want_power) if want_power else None
        if power_idx:
            lines3[power_idx[0]] = line
        elif line:
            lines3.append(line)
        plus = sorted(set(want_power) - set(file_power)); minus = sorted(set(file_power) - set(want_power))
        notes.append("power: " + "; ".join(x for x in [f"+{' '.join(plus)}" if plus else "", f"-{' '.join(minus)}" if minus else ""] if x))
    # -- blocks: a dropped part leaves its block line
    final = []
    for raw in lines3:
        if raw is None:
            continue
        body, comment = _split_comment(raw)
        w = body.split()
        if len(w) >= 2 and w[0].lower() == "block":
            keep = [r for r in w[2:] if r in parts]
            if len(keep) != len(w) - 2:
                raw = (f"block {w[1]} " + " ".join(keep) + (("  " + comment) if comment else "")) if keep else None
                if raw is None:
                    notes.append(f"block {w[1]}: every part gone; dropped")
                    continue
        final.append(raw)
    final, rule_notes = _prune_rules(final, parts, set(sheet_pins))
    notes += rule_notes
    final, block_notes = _place_in_blocks(final, parts, nets, blocks or {})
    notes += block_notes
    final, flag_notes = _flag_lines(final, flags or {})
    notes += flag_notes
    final, page_notes = _page_lines(final, pages or {})
    notes += page_notes
    text = "\n".join(final) + "\n"
    if text != circuit_path.read_text():
        circuit_path.write_text(text)
        notes.append(f"wrote {circuit_path}")
    else:
        notes.append(f"{circuit_path.name} already matches the sheet")
    return notes


def _keep_unnamed(sheet_nets: list | dict, file_pins: dict) -> dict:
    """name -> pins as the sheet has them, an unnamed net (N$ in its name:
    numbered by the reader in the order it met them) taking the circuit
    file's name for the same pins. Numbering again moved inputs_N$0 onto
    the pins that were inputs_N$1, and a board carries those names (the
    client board). Every rename resolves at once, so a swap of two
    numbers cannot collide; a net with no match keeps its own name."""
    pins = {n: set(p) for n, p, _ in sheet_nets if p} if isinstance(sheet_nets, list) else dict(sheet_nets)
    by_pins = {frozenset(p): n for n, p in file_pins.items()}
    anon = [n for n in pins if "N$" in n]
    taken = set(pins) - set(anon)
    final: dict = {}
    for n in anon:                                   # matched first: they claim the file's names
        t = by_pins.get(frozenset(pins[n]))
        if t and t not in taken:
            final[n] = t; taken.add(t)
    for n in anon:
        if n in final:
            continue
        t, k = n, 1
        while t in taken:
            k += 1; t = f"{n}_{k}"
        final[n] = t; taken.add(t)
    return {final.get(n, n): p for n, p in pins.items()}


def _page_lines(lines: list[str], pages: dict) -> tuple[list[str], list[str]]:
    """`page NAME BLOCK ...` lines as the project's sheets say. The
    new lines stand where the file's first page line stood, and a line the
    sheets still say keeps its own text and comment (every pull moved
    them under the last block line and dropped their comments). A file with
    none gets them after its last block line. A design that is one sheet
    has no page line and none is written."""
    if not pages:
        return lines, []
    is_page = lambda l: _split_comment(l)[0].split()[:1] == ["page"]
    old = {" ".join(_split_comment(l)[0].split()): l for l in lines if is_page(l)}
    new = [f"page {name} " + " ".join(blocks) for name, blocks in pages.items() if blocks]
    first = next((i for i, l in enumerate(lines) if is_page(l)), None)
    kept = [l for l in lines if not is_page(l)]
    if first is None:
        first = 1 + max((i for i, l in enumerate(kept) if _split_comment(l)[0].split()[:1] == ["block"]),
                        default=len(kept) - 1)
    out = kept[:first] + [old.get(n, n) for n in new] + kept[first:]
    notes = [] if list(old) == new else [f"pages: {', '.join(pages)}"]
    return out, notes


def _prune_rules(lines: list[str], parts: dict, nets: set[str]) -> tuple[list[str], list[str]]:
    """Take the parts the sheet no longer has out of the placement-rule
    lines, and a `drops` or `rail` line off a net it no longer has. Left
    naming them, the next load refused the file: `sch remove SW1` and a
    pull kept `column BOOT after U1.27 R3 SW1` (the CH32 core).
    A line left with nothing to say goes: face, rail, room and drops name
    one part; a group needs two, a column one, a draw one drawn part."""
    from .circuit import RULES, rule
    from . import library
    # a split part's bare ref names all its units: `tuck U1` over U1A..U1D
    # was dropped as naming a part the sheet no longer has (svf)
    split = library.units().split_ref
    bases = {split(p)[0] for p in parts if split(p)[1]}
    out, notes = [], []
    for raw in lines:
        body = re.split(r"(?:^|(?<=\s))#", raw, maxsplit=1)[0]      # circuit.py's comment rule: RE# is a pin
        w = body.split()
        if len(w) >= 2 and w[0].lower() == "label" and sh.net_name(w[1]) not in nets:
            notes.append(f"label {w[1]}: its net is not on the sheet; dropped")
            continue
        if not w or w[0].lower() not in RULES:
            out.append(raw)
            continue
        try:
            r = rule(w[0].lower(), w[1:], "")
        except ValueError:
            out.append(raw)                         # load reports it with its line number
            continue
        gone = [ref for ref, _pin in r.refs if ref not in parts and ref not in bases]
        net_gone = bool(r.net) and sh.net_name(r.net) not in nets
        if not gone and not net_gone:
            out.append(raw)
            continue
        drawn = sum(1 for ref, _pin in r.refs[:r.parts] if ref in parts or ref in bases)
        keep = [(ref, pin) for ref, pin in r.refs if ref in parts or ref in bases]
        said = " ".join(f"-{g}" for g in dict.fromkeys(gone)) or f"net {r.net} gone"
        if net_gone or {"group": len(keep) < 2, "column": not keep, "draw": not drawn}.get(r.verb, True):
            notes.append(f"{body.strip()}: {said}; nothing left to say, dropped")
            continue
        r.refs, r.parts = keep, drawn
        indent = raw[:len(raw) - len(raw.lstrip())]
        comment = raw[len(body):]
        out.append(indent + r.text() + (("  " + comment) if comment else ""))
        notes.append(f"{body.strip()}: {said}")
    return out, notes


def _q(text: str) -> str:
    """Quoted the way the circuit file writes it: bare when it can be,
    double quotes otherwise (`label="RATE"`, `flag IN in "2.2 to 5.5 V"`).
    shlex.quote reaches for single quotes, which parse the same and read
    like a different file."""
    import shlex
    if not text:
        return ""
    q = shlex.quote(text)
    if q != text and '"' not in text and "\\" not in text:
        return f'"{text}"'
    return q


def _without_pn(sp: sh.SheetPart, mpn: str) -> sh.SheetPart:
    """The sheet's value text less a part number printed after it behind a
    colon ("P-FET: AO4407A" is the label P-FET: pn=show, or a part number
    beside a value whose voltage takes the line under it), so a pull never
    files the part number as a label or a disagreeing value."""
    v = sp.value or ""
    if mpn and v.upper().endswith(": " + mpn.upper()):
        import copy
        sp = copy.copy(sp)
        sp.value = v[:-len(mpn) - 2].rstrip()
    return sp


def _filed_value(sp: sh.SheetPart, ref: str) -> tuple[str, str, str]:
    """(value, label, note): the value is the filed part's; the label is
    the sheet's Label field, else its value text when the part has no
    value of its own. A sheet value that disagrees with the filed part
    is noted, and the filed value written: the value is never edited."""
    from . import library
    try:
        comp = library.fetch(sp.lcsc or sp.mpn)
        filed = comp.value or ""
    except Exception:
        # unfiled: the sheet's value text stands, hidden or not. An imported
        # import hides the Value and it is the only place the MPN is written
        # (the client boards: CMP-030-000005-1 with RC0603FR-0710KL hidden)
        filed = sp.value or (getattr(sp, "fields", {}) or {}).get("Value", "")
        return filed, getattr(sp, "label", ""), ""
    label = getattr(sp, "label", "") or ""
    note = ""
    sp = _without_pn(sp, comp.mpn or sp.mpn)
    if filed:
        if sp.value and not values.same(sp.value, filed):
            note = (f"{ref}: the sheet's value says {sp.value!r}; {sp.lcsc or sp.mpn} is {filed}. The value is the part's and is written as {filed}; "
                    f"a different value is a different part number (fix it in the editor)")
    elif sp.value and not label and sp.value.upper() != (sp.mpn or "").upper():
        label = sp.value                                # a connector's CHAIN_A: the sheet's text is its label
    return filed, label, note


def _part_line(sp: sh.SheetPart, kind: str = "") -> str:
    from . import library
    filed, label, _ = _filed_value(sp, sp.ref)
    return f"part {sp.ref} {library.one_word(sp.ident)}" + (f" {filed}" if filed else "") + (f" label={_q(label)}" if label else "") + (f" kind={kind}" if kind else "")


def _kinds(pin_map: dict, parts: dict, nets: list) -> dict[str, str]:
    """ref -> kind= for the parts whose refdes says nothing (SW1, Q1, Y1):
    what circuit.load would otherwise refuse. Two nets and few pins is
    a passive, the way classify_ref reads an R; anything else an ic."""
    from .model import classify_ref
    npins = {ref: len({v for v in m.values()}) for ref, m in pin_map.items()}
    on = {}
    for name, pins, _ in nets:
        for ref, _ in pins:
            on.setdefault(ref, set()).add(name)
    out = {}
    for ref in parts:
        n = npins.get(ref, 0)
        if classify_ref(ref, n, len(on.get(ref, ())) == 2) is None:
            out[ref] = "passive" if n <= 4 and len(on.get(ref, ())) == 2 else "ic"
    return out


def _resolve(pin_map: dict, ref: str, pin: str) -> str:
    m = pin_map.get(ref, {})
    return m.get(pin) or m.get("".join(ch for ch in pin.upper() if ch not in " _")) or pin


def _place_in_blocks(lines: list[str], parts: dict, nets: list, stated: dict) -> tuple[list[str], list[str]]:
    """Block lines brought to what the sheet says. `stated` wins: the ref
    goes in that block's line (made if new) and out of the others. A
    part in no line and not stated joins the block its non-power nets
    reach when every wired neighbour is in one block; two blocks or none
    is a note, not a guess."""
    notes = []
    idx = {}
    members: dict[str, list[str]] = {}
    for i, raw in enumerate(lines):
        body, _ = _split_comment(raw)
        w = body.split()
        if len(w) >= 2 and w[0].lower() == "block":
            idx[w[1]] = i
            members[w[1]] = w[2:]
    block_of = {r: n for n, refs in members.items() for r in refs}
    want = dict(stated)
    # the wiring rule for the rest
    neigh: dict[str, set] = {}
    for name, pins, is_power in nets:
        if is_power:
            continue
        refs = {ref for ref, _ in pins}
        for r in refs:
            neigh.setdefault(r, set()).update(refs - {r})
    for ref in parts:
        if ref in want or ref in block_of or not members:      # a design with no block lines is not nagged per part
            continue
        near = {block_of[n] for n in neigh.get(ref, ()) if n in block_of}
        if len(near) == 1:
            want[ref] = near.pop()
            notes.append(f"{ref}: joins block {want[ref]}, wired to it")
        elif near:
            notes.append(f"{ref}: in no block; its wires reach {', '.join(sorted(near))}: set its Block property in KiCad, or sch add --block")
        else:
            notes.append(f"{ref}: in no block and wired to nothing yet; set its Block property in KiCad, or sch add --block")
    changed = False
    for ref, name in want.items():
        if ref not in parts:
            continue
        if block_of.get(ref) == name:
            continue
        for n, refs in members.items():
            if ref in refs and n != name:
                refs.remove(ref); changed = True
        members.setdefault(name, [])
        if ref not in members[name]:
            members[name].append(ref); changed = True
        if ref in stated:
            notes.append(f"{ref}: block {name}, as the sheet says")
    if not changed:
        return lines, notes
    out = []
    for i, raw in enumerate(lines):
        body, comment = _split_comment(raw)
        w = body.split()
        if len(w) >= 2 and w[0].lower() == "block":
            refs = members.get(w[1], [])
            if not refs:
                continue
            out.append(f"block {w[1]} " + " ".join(refs) + (("  " + comment) if comment else ""))
        else:
            out.append(raw)
    for name, refs in members.items():
        if name not in idx and refs:
            out.append(f"block {name} " + " ".join(refs))
    return out, notes
