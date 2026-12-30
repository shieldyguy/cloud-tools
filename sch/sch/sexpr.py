# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""KiCad's s-expression files: the reader and writer live in lcsc2kicad.sx
(stdlib only, so pcb shares them); this module is sch's name for them."""
from lcsc2kicad.sx import Str, atom, dump, find, floats, get, num, parse  # noqa: F401


def hidden(node: list) -> bool:
    """A property's or label's hide flag. KiCad 8 and later write it on the
    property, `(hide yes)`; older files and sch's own writer put it inside
    `(effects ...)`, and KiCad 7 wrote it there as a bare `hide`. All read as
    hidden here; `(hide no)` and no flag as shown."""
    for owner in (node, get(node, "effects")):
        if not owner:
            continue
        if any(not isinstance(c, list) and str(c) == "hide" for c in owner[1:]):
            return True
        h = get(owner, "hide")
        if h is not None:
            return len(h) == 1 or str(h[1]) == "yes"
    return False
