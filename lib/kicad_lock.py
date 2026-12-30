# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""KiCad's lock files beside a design, and the headless servers our verbs leave.

KiCad (the pin's include/lockfile.h) writes ~NAME.EXT.lck beside each file it
opens -- the project, the sheet, the board -- holding {"hostname",
"username", "token"} as JSON, and keeps an flock on it for as long as the
process lives. No pid is written; the flock is the liveness test, and it is
the one KiCad itself uses (LOCKFILE::Inspect, FILE_LOCK::OpenForInspect).

A clean exit, SIGTERM included, removes the file. A SIGKILLed KiCad leaves it
with nobody holding it: clear() takes those away. A python killed while its
kipy KiCad(headless=True) was open leaves the `kicad-cli api-server` running
on, holding its locks for good, and the window then asks "already open by
someone at Mac". kipy names that server's socket api-PID-HEX.sock after
the python that started it; reap() ends the ones whose python is gone.

A lock somebody holds is never touched: a live KiCad, the window or another
session's server, keeps its lock."""
import errno
import fcntl
import os
import re
import signal
import subprocess
import time
from pathlib import Path

_SOCK = re.compile(r"\bapi-server\b.*--socket\s+\S*/api-(\d+)-[0-9a-f]+\.sock\b")


def held(lock: Path) -> bool:
    """Whether a live process holds the flock on `lock` (KiCad's own test)."""
    try:
        fd = os.open(lock, os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError as e:
        return e.errno in (errno.EWOULDBLOCK, errno.EAGAIN)
    finally:
        os.close(fd)


def locks(where: Path) -> list[Path]:
    """The KiCad lock files in `where` (a folder, or the folder of a file)."""
    d = Path(where)
    if not d.is_dir():
        d = d.parent
    return sorted(d.glob("~*.lck"))


def clear(where: Path) -> list[Path]:
    """Remove every lock in `where` that nobody holds; returns the ones removed.
    The flock is taken first and the file unlinked under it, as KiCad's own
    UnlockFile does, so a KiCad starting this instant cannot lose a lock it
    has just written."""
    gone = []
    for lock in locks(where):
        try:
            fd = os.open(lock, os.O_RDWR)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            continue                                          # held: a live KiCad
        try:
            lock.unlink()
            gone.append(lock)
        except OSError:
            pass
        finally:
            os.close(fd)
    return gone


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def orphans() -> list[int]:
    """Pids of kipy-started api-servers whose starting python is gone."""
    try:
        out = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        m = _SOCK.search(cmd)
        if m and "kicad-cli" in cmd and pid.isdigit() and not _alive(int(m.group(1))):
            found.append(int(pid))
    return found


def reap() -> list[int]:
    """End every orphaned kipy api-server: SIGTERM (it removes its own locks),
    SIGKILL after 5 s. Returns the pids ended."""
    pids = orphans()
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except ProcessLookupError:
            pass
    end = time.monotonic() + 5
    for p in pids:
        while _alive(p) and time.monotonic() < end:
            time.sleep(0.05)
        if _alive(p):
            try:
                os.kill(p, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return pids


def tidy(where: Path) -> None:
    """Before a headless session opens a design or the window is pointed at it:
    orphaned servers ended, stale locks in its folder cleared. Says nothing."""
    try:
        reap()
        clear(where)
    except Exception:
        pass
