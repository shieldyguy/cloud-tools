# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run: flip.py BOARD OUT REF...

Each REF put on the other side by KiCad's own flip (the pinned 11 build's
FlipItems, left-right about the footprint's position), saved as OUT. The
refs flipped on stdout; a ref not on the board as "no footprint REF" on
stderr."""
import sys

import door

k, b = door.open_board(sys.argv[1])
have = door.refs(b)
todo = []
for ref in sys.argv[3:]:
    if ref in have:
        todo.append(have[ref])
    else:
        print("no footprint " + ref, file=sys.stderr)
done = b.flip_items(todo) if todo else []
door.save(b, sys.argv[2])
k.close()
print(" ".join(f.reference_field.text.value for f in done))
