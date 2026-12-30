# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""KiCad's own render of a board, through kicad-cli: the only picture with
the silk text on it (`pcb look` draws none). The copper packet carries the
top one; `pcb render` makes either side on its own."""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import kicad


def render(board: Path, png: Path, side: str = "top", width: int = 1400, height: int = 1000,
           fitted: bool = False, _checked: bool = False) -> tuple[Path | None, str]:
    """(the PNG, '') or (None, why). 1400 x 1000 by default, at zoom 1, quality high.
    fitted: the DNP parts drawn bare (a copy without their models, beside the board for ${KIPRJMOD}).
    A part without a body is refused (kicad.models_refusal), checked on the board itself."""
    if not _checked:
        gone = kicad.models_refusal(Path(board))           # a body-less render is never drawn silently
        if gone:
            return None, gone
    if fitted:
        from . import models
        b = Path(board)
        text = b.read_text(encoding="utf-8")
        out, last = [], 0
        for a, e, _lib, _ref, dnp in models.footprints(text):
            if dnp:
                out += [text[last:a], models._set_models(text[a:e], "", 2)]
                last = e
        tmp = b.with_name(f".{b.stem}.fitted{b.suffix}")
        tmp.write_text("".join(out) + text[last:], encoding="utf-8")
        try:
            return render(tmp, png, side, width, height, _checked=True)
        finally:
            for t in (tmp, tmp.with_suffix(".kicad_prl")):     # kicad-cli leaves a .kicad_prl beside it
                t.unlink(missing_ok=True)
    exe = kicad.cli(board)
    if not exe:
        return None, "kicad-cli not found (KICAD_CLI, or on PATH)"
    out = Path(png)
    board, png = Path(board).resolve(), out.resolve()             # kicad-cli runs in the board's folder
    png.parent.mkdir(parents=True, exist_ok=True)
    if png.exists():
        png.unlink()
    r = subprocess.run([exe, "pcb", "render", "--side", side, "--zoom", "1.0", "--width", str(width), "--height", str(height),
                        "--quality", "high", "--background", "opaque", "-o", str(png), board.name],
                       cwd=str(board.parent), capture_output=True, text=True, timeout=600, env=kicad.kicad_env())
    if not png.exists():
        return None, f"kicad-cli pcb render failed: {(r.stderr or r.stdout).strip()[-300:] or 'no output'}"
    return out, ""
