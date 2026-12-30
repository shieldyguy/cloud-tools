# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What counts as a rail, in one place.

Power and ground are always power port symbols, never plain
net labels. Real deal stuff.

A rail is global by name in every CAD, which is what makes it a rail:
two sheets that both draw GND are drawing one net without a wire between
them. A rail drawn as a plain label still connects -- KiCad joins labels
of one name on one sheet -- so the drawing reads right and the error is
silent. It surfaces one layer out: `sch pull` reads the power line off
the symbols on the sheet, so a rail drawn as a label is not in it, and
`sch paste` then treats that net as the block's own and prefixes it.
The INA in isense-ina180a1 arrived on ISENSE_+3V3, supplied by nothing,
and the DRV8870's VREF the same way an hour later.

Hence the name test below rather than the `power` line alone: the power
line is exactly what the fault destroys, so it cannot be the thing that
detects it.
"""
from __future__ import annotations

import re

# Names that are a rail whatever a circuit file says. Voltages in every
# form a sheet writes them (+3V3, 5V, +24V, -12V), the ground family, and
# the supply pins' own names. Deliberately not here: VIN, VOUT, VREF,
# VMOT, VBB and the rest -- each is a rail on one sheet and a signal on
# the next, so those are known by the `power` line and nothing else.
RAIL = re.compile(r"^([+-]?\d+V\d*|GND|AGND|DGND|GNDA|GNDD|PGND|VSS|VEE|VCC|VDD|VBUS|VBAT)$", re.I)


def is_rail(name: str, declared: set[str] | None = None) -> bool:
    """A net that must be drawn as a power symbol: one the circuit file
    declares `power`, or one whose name says so on any sheet."""
    if not name:
        return False
    return bool(RAIL.match(name)) or (declared is not None and name in declared)


def undeclared(names, declared: set[str]) -> list[str]:
    """Rails by name that the circuit file's `power` line does not carry.
    A pull writes that line off the sheet's symbols, so this is the list
    a paste would get wrong."""
    return sorted({n for n in names if RAIL.match(n or "") and n not in declared})
