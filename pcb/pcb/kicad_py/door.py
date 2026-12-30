# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Shared by the kicad_py scripts that run on kipy: a headless session on the
pinned KiCad 11 build, the board it opened, and a save
that lands where asked. Run by kicad.kipy_run, which sets KICAD11_CLI."""
import atexit
import importlib.util
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

from kipy import KiCad


def _lock():
    """lib/kicad_lock.py beside this repo, else ~/tools's."""
    for c in (Path(__file__).resolve().parents[3] / "lib" / "kicad_lock.py", Path.home() / "tools" / "lib" / "kicad_lock.py"):
        if c.is_file():
            spec = importlib.util.spec_from_file_location("kicad_lock", c)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None


def _end(signum, frame):
    sys.exit(128 + signum)                                    # unwinds through atexit, which closes the session


def open_board(path: str):
    """(kicad, board): the pinned build's headless server with `path` loaded.
    The session closes when the script ends, however it ends short of
    SIGKILL, and the server takes its lock beside the board with it; a lock
    there whose holder is gone is cleared first (lib/kicad_lock.py)."""
    lock = _lock()
    if lock:
        lock.tidy(Path(path))
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, _end)
    # kipy's 2 s default gives the server 5 s to come up and answer: a board carrying its footprints'
    # 3-D models (the client client board, 15 MB) needs longer to load, and a refill longer to answer.
    k = KiCad(headless=True, kicad_cli_path=os.environ["KICAD11_CLI"], file_path=path,
              timeout_ms=int(os.environ.get("KIPY_TIMEOUT_MS", "180000")))
    atexit.register(_close, k, path, lock)
    return k, k.get_board()


def _close(k, path, lock) -> None:
    try:
        k.close()
    except Exception:
        pass                                                   # a script that closed it already
    if lock:
        lock.clear(Path(path))


def save(board, out: str) -> None:
    """The board written to `out` in the pinned build's format. Saved into a
    scratch folder first: save_as beside an existing .kicad_dru or .kicad_pro
    is refused by the editor, and most outputs sit beside their project."""
    d = tempfile.mkdtemp(prefix="kipy-save-")
    try:
        p = os.path.join(d, os.path.basename(out))
        board.save_as(p, include_project=False)
        shutil.copy(p, out)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def mm(nm: float) -> float:
    return nm / 1e6


def refs(board) -> dict:
    """reference -> FootprintInstance."""
    return {f.reference_field.text.value: f for f in board.get_footprints()}
