# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A stacked pin: several pin numbers drawn at one place, one node.

KiCad's own libraries draw a chip's two or three same-name power pins on
top of each other and hide all but one: the ATmega328's VCC on 4 and 6,
a clock buffer's three VDDs and three GNDs. The drawing shows one pin;
the board still has a pad for every number. Before this, the drawn pin
was wired once and the sheet read back with three pin numbers on that
wire, which the netlist guard (connectivity.py) saw as a connection the
circuit file never made, and nothing was written: 250 parts of the public
library refused, 45 of its 95 MCUs.

One rule, in one place, so the file, the drawing, the guard and the
netlist cannot disagree:

    pins at one place in one unit are one drawn pin whose net carries
    all of them.

The place makes the stack, not the name: KiCad's own stacks often name
the extra pins by their own number (an AQH2223's 1/3/4) or by their own
pad (a triac's A2 and A4), and a pin drawn where another is cannot be
wired apart from it whatever it is called.

So a circuit file that names any one of a stack (or the pin's name) puts
the whole stack on that net; the guard folds every number of a stack to
the one that is drawn, and sees one node; and the netlist handed to the
board still lists every physical pin number, because every number is on
the net. Naming two members of one stack on two nets is a mistake in the
file -- the symbol cannot draw it -- and `circuit.load` says so.

A `bypass` line still speaks of a physical pin: `bypass C1 U1.4` and
`bypass C2 U1.6` on one stacked VDD are two caps on one drawn pin, one
for each pad, and docs/pin-blocks.md says how they are drawn.
"""
from __future__ import annotations


def groups(part) -> list[list[str]]:
    """Every stack of `part`, as lists of pin numbers; the drawn pin first.
    Pins that stand alone are not listed. The rule itself is one function,
    `lcsc2kicad.part.pin_stacks`, which the KiCad writer reads too."""
    return part.comp.symbol.stacks()


def members(part, num: str) -> list[str]:
    """The pin numbers drawn where `num` is, the drawn one first; `[num]`
    when the pin stands alone."""
    for g in groups(part):
        if num in g:
            return g
    return [num]


def drawn(part, num: str) -> str:
    """The number of the pin actually drawn for `num`'s stack: `num`
    itself when it stands alone."""
    return members(part, num)[0]


def folder(circuit):
    """(ref, number) -> (ref, the drawn number of its stack), for folding a
    sheet's or a netlist's pins down to the nodes the drawing has. A split
    part is keyed under both its unit's refdes and the base refdes KiCad's
    netlist names. Built once per circuit; a part with no stack costs
    nothing."""
    alias: dict[tuple[str, str], str] = {}
    for ref, part in circuit.parts.items():
        for g in groups(part):
            for n in g[1:]:
                alias[(ref, n)] = g[0]
                alias[(getattr(part, "base_ref", "") or ref, n)] = g[0]
    if not alias:
        return lambda k: k
    return lambda k: (k[0], alias.get(k, k[1]))
