# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Two ngspice runs at a time on this machine, every session and worktree.

A subagent ran ten ngspice processes of one vendor model at once, one
at 4.6 GB, on one workstation; two at a time was a line in a prompt
after that. Now sim takes one of two slots before ngspice starts: mkdir is the lock
(atomic), the
slot holds the pid and what it runs, TMPDIR is per user and shared by every
session. A third run waits and says who holds them, or with --no-wait exits
2 naming them. A slot whose pid is gone, or is no longer a python, was left
by a killed run and is taken over, saying so.
"""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SLOTS = 2


class Busy(Exception):
    """Both slots are held; the message names the holders."""


def base() -> Path:
    return Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "tools-sim.lock"


def _live(pid: str) -> bool:
    if not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    cmd = subprocess.run(["ps", "-o", "command=", "-p", pid], capture_output=True, text=True).stdout.lower()
    return any(w in cmd for w in ("python", "sim", "pytest"))


def holders(root: Path | None = None) -> list[str]:
    root = root or base()
    out = []
    for n in range(1, SLOTS + 1):
        d = Path(f"{root}.{n}")
        pid = (d / "pid").read_text().strip() if (d / "pid").exists() else "?"
        what = (d / "what").read_text().strip() if (d / "what").exists() else ""
        out.append(f"pid {pid}, {what}")
    return out


class Slot:
    def __init__(self, path: Path):
        self.path = path

    def release(self) -> None:
        if self.path and self.path.exists() and (self.path / "pid").exists() \
                and (self.path / "pid").read_text().strip() == str(os.getpid()):
            shutil.rmtree(self.path, ignore_errors=True)
        self.path = None


def _try(root: Path, what: str) -> Slot | None:
    for n in range(1, SLOTS + 1):
        d = Path(f"{root}.{n}")
        try:
            d.mkdir(parents=False)
        except FileExistsError:
            pid = (d / "pid").read_text().strip() if (d / "pid").exists() else ""
            if not pid:
                time.sleep(0.5)                                  # made, pid not written yet
                pid = (d / "pid").read_text().strip() if (d / "pid").exists() else ""
            if pid and _live(pid):
                continue
            print(f"sim: took over ngspice slot {n} of pid {pid or 'unknown'}, which is not running", file=sys.stderr)
            shutil.rmtree(d, ignore_errors=True)
            try:
                d.mkdir(parents=False)
            except FileExistsError:
                continue
        (d / "pid").write_text(str(os.getpid()))
        (d / "what").write_text(f"{what}, started {time.strftime('%H:%M:%S')}")
        s = Slot(d)
        atexit.register(s.release)
        return s
    return None


def take(what: str, wait: bool = True, root: Path | None = None, poll: float = 2.0) -> Slot:
    """One of the two ngspice slots, or Busy when both are held and wait is
    False. Waiting, the holders are said once on stderr."""
    root = root or base()
    root.parent.mkdir(parents=True, exist_ok=True)
    said = False
    while True:
        s = _try(root, what)
        if s:
            return s
        held = "; ".join(holders(root))
        if not wait:
            raise Busy(f"sim: two ngspice runs at a time on this machine, and two are going: {held}; run this again after one exits")
        if not said:
            print(f"sim: two ngspice runs are going ({held}); waiting for a slot", file=sys.stderr)
            said = True
        time.sleep(poll)
