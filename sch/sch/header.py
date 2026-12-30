# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A dev-board header into the circuit file, in the house pin order:
pin 1 GND, pin 2 the supply, then the signals as given.

    sch header DESIGN.txt J2 61300811121 --signals GPB0 GPB1 GPB2 GPB3 GPB4 GPB5 [--label PORTB] [--block HDR]

The supply is --supply, else a rail the signals' chips are on, else one
made on the board rather than one arriving (on another connector, or
named VIN, VBUS, VBAT, *_IN), in the `power` line's order.
Give the signals in the order the chip's pins leave the package toward
the header: the verb cannot see the board, so the order said is the
order written. Each signal is a net already in the file.

A ref already in the file is rewritten: its part line and its pins come
off every net, its block line keeps it. A new header in a design drawn in
blocks goes in a block of its own, named by --block, else by --label
(PORTB), else HDR: every dev board's connectors had one, and a header in
no block was dropped beside its first net's pin, over another part. Pins past the last signal stay
open. A part with fewer pins than 2 + signals is refused, with the
header sizes `parts find pin header` lists. The circuit file is kept as
build/DESIGN.before-header.txt first.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path


def header_sizes() -> list[str]:
    """The pin headers the library holds, as `NP LCSC`, from `parts find
    pin header`; empty when the tool is not there."""
    from . import library
    try:
        out = subprocess.run([library.PARTS, "find", "pin", "header"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    sizes = []
    for line in out.splitlines():
        m = re.search(r"\b(C\d+)\s+\S*?_(\d+)P[-_]", line)
        if m:
            sizes.append((int(m.group(2)), m.group(1)))
    return [f"{n}P {c}" for n, c in sorted(set(sizes))]


def _drop_ref(lines: list[str], ref: str) -> tuple[list[str], list[str]]:
    """The ref's part line out and its pins off every net line; a net
    left with no pins goes too. The block line keeps the ref."""
    from .circuit import split_comment
    out, notes = [], []
    for line in lines:
        body, comment = split_comment(line)
        w = body.split()
        if w and w[0].lower() == "part" and len(w) > 1 and w[1] == ref:
            notes.append(f"was: {body.strip()}")
            continue
        if w and w[0].lower() == "net" and len(w) > 1:
            pins = [p for p in w[2:] if p.split(".", 1)[0] != ref]
            if len(pins) != len(w) - 2:
                if not pins:
                    notes.append(f"net {w[1]} held only {ref}; dropped")
                    continue
                line = " ".join(["net", w[1]] + pins) + (("  " + comment) if comment else "")
        out.append(line)
    return out, notes


def _supply_for(circ, signals: list[str], gnd: str, ref: str = "") -> str:
    """Pin 2's rail when --supply is not given: a power net the signals'
    chips are on, else one made on the board over one arriving on another
    connector or named as an input (VIN, VBUS, VBAT, *_IN), in the power
    line's order; else the first power net. A buck board's output header got VIN, the rail coming in.
"""
    from . import check
    by = {n.name: n for n in circ.nets}
    rails = [n for n in getattr(circ, "power_order", []) if n in by and n != gnd and not check.is_ground(by[n])]
    rails += [n.name for n in circ.nets if n.power and n.name != gnd and not check.is_ground(n) and n.name not in rails]
    chips = {r for s in signals if s in by for r, _p in by[s].pins if not r.upper().startswith("J")}
    on_chips = [n for n in rails if any(r in chips for r, _p in by[n].pins)]
    if on_chips:
        return on_chips[0]
    # arriving: on another connector, or named as an input (VIN, VBUS, VBAT,
    # *_IN): power-buck's VIN comes in from J1 through the protection FET
    conn = lambda r: r.upper().startswith("J") and r != ref
    named_in = lambda n: re.fullmatch(r"\+?(VIN|VBUS|VBAT|VSYS|VIN_\w+|\w+_IN|VBUS_\w+)", n.upper()) is not None
    incoming = {n for n in rails if named_in(n) or any(conn(r) for r, _p in by[n].pins)}
    made = [n for n in rails if n not in incoming]
    return (made or rails or [""])[0]


def header(pj, ref: str, ident: str, signals: list[str], label: str = "", block: str = "", fetch=None, supply: str = "") -> int:
    from . import circuit as cf, check
    from .design_add import edit_circuit
    path = pj.circuit
    circ = cf.load(path, fetch)
    by = {n.name: n for n in circ.nets}
    unknown = [s for s in signals if s not in by]
    if unknown:
        print(f"refused: no net {', '.join(unknown)} in {path.name}; --signals names nets the chip's pins are already on", file=sys.stderr)
        return 2
    if len(set(signals)) != len(signals):
        print("refused: a signal is named twice", file=sys.stderr)
        return 2
    gnd = next((n for n in circ.power_order if n in by and check.is_ground(by[n])), "")
    gnd = gnd or next((n.name for n in circ.nets if check.is_ground(n)), "")
    if supply and (supply not in by or not by[supply].power):
        print(f"refused: --supply {supply} is not a power net of {path.name}", file=sys.stderr)
        return 2
    supply = supply or _supply_for(circ, signals, gnd, ref)
    if not gnd or not supply:
        print(f"refused: {path.name} has no {'ground' if not gnd else 'supply'} net; "
              "the power line names both (`power +3V3 GND`)", file=sys.stderr)
        return 2
    bad = [s for s in signals if s in (gnd, supply)]
    if bad:
        print(f"refused: {', '.join(bad)} is pin 1 or 2 already; --signals is what follows them", file=sys.stderr)
        return 2
    try:
        comp = fetch(ident)
    except Exception as e:
        print(f"refused: {ident}: {e}", file=sys.stderr)
        return 2
    pins = sorted((q.number for q in comp.symbol.pins), key=check._pin_key)
    need = 2 + len(signals)
    if len(pins) < need:
        sizes = header_sizes()
        print(f"refused: {ident} has {len(pins)} pins; GND, {supply} and {len(signals)} signals want {need}. "
              + (f"`parts find pin header` lists: {', '.join(sizes)}" if sizes else "`parts find pin header` lists the sizes filed")
              + (f"; none is {need} pins or more: `parts get` one, or split the signals over two headers"
                 if sizes and all(int(s.split('P')[0]) < need for s in sizes) else ""), file=sys.stderr)
        return 1
    said = cf.parse(path)
    in_block = next((b for b, refs in said.blocks if ref in refs), "")
    if not in_block and not block and said.blocks:
        taken = {b for b, _refs in said.blocks}
        stem = re.sub(r"[^A-Za-z0-9]", "", label).upper() or "HDR"
        block, k = stem, 2
        while block in taken:
            block, k = f"{stem}{k}", k + 1
    pj.make_work()
    backup = pj.work / f"{pj.name}.before-header.txt"
    shutil.copyfile(path, backup)
    lines, notes = _drop_ref(path.read_text().splitlines(), ref)
    path.write_text("\n".join(lines) + "\n")
    wiring = [(gnd, pins[0]), (supply, pins[1])] + [(s, pins[2 + i]) for i, s in enumerate(signals)]
    try:
        notes += edit_circuit(path, ref, ident, "", "connector", label, wiring, "" if in_block else block)
        cf.load(path, fetch)
    except (SystemExit, ValueError) as e:
        shutil.copyfile(backup, path)
        print(f"refused: {e}; {path.name} is as it was", file=sys.stderr)
        return 1
    for n in notes:
        print(f"header:  {n}", file=sys.stderr)
    spare = pins[need:]
    print(f"header:  {ref} {ident}: " + ", ".join(f"{p}={n}" for n, p in wiring)
          + (f"; pins {', '.join(spare)} open" if spare else "") + f"  (--supply NET puts another rail on pin {pins[1]})")
    print(f"next:    sch build {path}  (or sch rebuild --block {in_block or block or 'BLOCK'} when it is drawn)", file=sys.stderr)
    print(f"undo:    cp {backup} {path}", file=sys.stderr)
    return 0
