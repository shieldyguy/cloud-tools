# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A pin search's moves written into the circuit file (sch pins --apply).

Only the MCU's pin token on each moved net's `net` line changes, in the style the
file already uses: `U1.23` stays a number, `U1.PA6` stays a name. A trailing
comment that opens with the old pin's name (`# PA6, ADC IN6`) is rewritten to the
new pin and the signal that gives the net its need; any other comment is left
and reported. `needs` lines name nets, not pins, and do not change. Plan prose
that still names a moved pin is reported, not rewritten.
"""
from __future__ import annotations

import re


def _pin_key(name: str) -> str:
    """PA14-BOOT0 and PA14 match; PA11 [PA9] is PA11."""
    return re.split(r"[\s\[(/-]", name.strip(), maxsplit=1)[0].upper()


def rewrite(text: str, ref: str, moves, sym_names: dict[str, str], st_names: dict[str, str],
            gives: dict[tuple[str, str], str]) -> tuple[str, list[str]]:
    """(the circuit file with the moves written, notes for the person).

    moves: objects with .net, .frm, .to (package positions); sym_names: the
    circuit symbol's pin number -> pin name; st_names: position -> ST's pin
    name; gives: (net, position) -> the signal that gives the net its need."""
    by_net = {m.net: m for m in moves}
    notes: list[str] = []
    touched: set[str] = set()
    out = []
    tok = re.compile(r"(?<![\w.])" + re.escape(ref) + r"\.([^\s#]+)")
    for raw in text.splitlines(keepends=True):
        body, hash_, comment = raw.partition("#")
        words = body.split()
        if len(words) < 2 or words[0].lower() != "net" or words[1] not in by_net:
            out.append(raw)
            continue
        m = by_net[words[1]]
        old_keys = {m.frm, _pin_key(sym_names.get(m.frm, "")), _pin_key(st_names.get(m.frm, ""))} - {""}

        def swap(match):
            pin = match.group(1)
            if pin not in old_keys and _pin_key(pin) not in old_keys:
                return match.group(0)
            touched.add(m.net)
            new = m.to if pin.isdigit() else (sym_names.get(m.to) or _pin_key(st_names.get(m.to, m.to)))
            return f"{ref}.{new}"

        body = tok.sub(swap, body)
        if hash_:
            first = comment.strip().split(",")[0].split()[0] if comment.strip() else ""
            if first and _pin_key(first) in old_keys:
                sig = gives.get((m.net, m.to), "")
                new_pin = _pin_key(st_names.get(m.to, m.to))
                if sig == "GPIO" and "EXTI" in comment.upper():
                    # a comment that named the old EXTI line names the new one (# PB15, EXTI15 -> # PB14, EXTI14)
                    line = re.match(r"P[A-K](\d+)", new_pin)
                    sig = f"EXTI{line.group(1)}" if line else ""
                new_comment = new_pin + (f", {sig}" if sig and sig != "GPIO" else "")
                ending = "\n" if raw.endswith("\n") else ""
                comment = f" {new_comment}{ending}"
            elif comment.strip():
                notes.append(f"{m.net}: its comment `#{comment.rstrip()}` may name the old pin; left as it is")
        out.append(body + hash_ + comment)
    for m in moves:
        if m.net not in touched:
            notes.append(f"{m.net}: no `net` line names {ref}.{m.frm}; nothing written for it")
    moved_names = {_pin_key(st_names.get(m.frm, "")) for m in moves} - {""}
    for i, raw in enumerate(out):
        if raw.lstrip().lower().startswith("plan "):
            said = sorted({w for w in re.findall(r"\bP[A-K]\d{1,2}\b", raw) if w in moved_names})
            if said:
                notes.append(f"plan line {i + 1} names moved pins {' '.join(said)}; its pin claims need rewriting")
    return "".join(out), notes
