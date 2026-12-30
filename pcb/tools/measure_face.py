#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""measure_face.py BOARD "FACE" — a TrueType face's silk text widths as KiCad draws them, written to pcb/pcb/faces/FACE.json for pcb silk

`pcb silk --font FACE` lays pin names and the board's name by text width. A face
nobody measured is taken as the wider of Helvetica and RANCHERO glyph by glyph,
which runs wide. This measures FACE on this machine through KiCad's own text
boxes (labels.kicad_dump, on any board KiCad reads) and writes its table:

    adv     each character's ink width at size 1
    kern    for each pair, the pair's ink width less its two characters'
            (side bearings and kerning together)
    height  twice the farthest ink from the anchor line, over "Hgjpqy(|"

silk.text_width reads it as it reads fontmetrics.FACES: a string's width is its
characters' adv plus each adjacent pair's kern. Run once per face; commit the file.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pcb import labels  # noqa: E402

CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+-_/.,:()#~*=<>[]!?&%'\""


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    board, face = Path(sys.argv[1]), sys.argv[2]
    want = {(c, "F") for c in CHARS} | {(a + b, "F") for a in CHARS for b in CHARS} | {("H H", "F"), ("HH", "F"), ("Hgjpqy(|", "F")}
    m = labels.kicad_dump(board, want, face, 1.0, 0.15)["measure"]
    w = lambda t: m[f"{t}|F|0"][2] - m[f"{t}|F|0"][0]
    adv = {c: round(w(c), 4) for c in CHARS}
    adv[" "] = round(w("H H") - w("HH"), 4)
    kern = {a + b: round(w(a + b) - w(a) - w(b), 4) for a in CHARS for b in CHARS}
    box = m["Hgjpqy(|" + "|F|0"]
    out = Path(__file__).resolve().parents[1] / "pcb" / "faces" / f"{face}.json"
    out.write_text(json.dumps({"face": face, "adv": adv, "kern": kern, "height": round(2 * max(abs(box[1]), abs(box[3])), 4)},
                              indent=0, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{out}: {len(adv)} characters, {len(kern)} pairs, height {2 * max(abs(box[1]), abs(box[3])):.3f} per mm of size")
    print(f"  GND at 1.0 mm: {w('G') + w('N') + w('D') + kern['GN'] + kern['ND']:.3f} mm by the table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
