# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Where a design's files live.

    NAME.pdf        the sheet, printed from the tool's own SVG (build writes it)
    NAME-bom.xlsx   one-sheet BOM (build writes it)
    docs/           NAME.txt the circuit, sim.txt, circuit.md, pins.md, the rest of the writing
    kicad/          NAME.kicad_sch, NAME.kicad_pcb, the project, the lib tables, PARTS.kicad_sym, parts.lock (footprints and STEPs: the parts repo's kicad/)
    build/sch/      everything sch makes: layout.json, review.txt, report.txt, NAME.svg, tiles/
    build/pcb/      everything pcb makes
    build/sim/      everything sim makes

A design keeps its files in folders by what made them. The root holds
what a person recognises. `sch tidy` gives a folder this shape; a file still
at the root reads from there until it does, and status says so.
Every verb takes any of the design's files (or the folder) and resolves
the rest from it.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

SHEET_SUFFIXES = (".kicad_sch",)
TARGETS = ("kicad",)                        # the one EDA these tools write
SHEET_SUFFIX = {"kicad": ".kicad_sch"}
BOARD_SUFFIX = {"kicad": ".kicad_pcb"}


# build/ is scratch: before-copies, trial boards, renders, logs. The state the
# tools read back is kept; the rest stays on disk as the undo trail and out of
# git. a client board, the control board and the headlight left 1.1 GB of it to commit.
# A rule the tools hold, written where build/ is made.
SCRATCH_HEAD = "# written by sch/pcb (sch/project.py keep_scratch_out): build/ is scratch; only what the tools read back is kept"
# only the directories that hold state are opened again: `!*/` opened every one, and the KiCad.
# history git repos under old before-copy folders went in as embedded repositories
SCRATCH_KEEP = """*
!.gitignore
!sch/
!sch/tiles/
!pcb/
!sim/
!sch/layout.json
!sch/review.txt
!sch/windows.json
!sch/report.txt
!sch/handed-over.txt
!sch/*.kicad_sch
sch/*.before-*.kicad_sch
!sch/tiles/*.svg
!pcb/blocks.json
!pcb/review.txt
!pcb/review-rounds.json
!pcb/verdicts.json
!pcb/frame.json
!sim/report.txt
"""


def keep_scratch_out(build: Path) -> None:
    """build/.gitignore, written when missing or when it is ours and stale;
    a hand-written one is left alone."""
    try:
        if not build.is_dir():
            return
        f = build / ".gitignore"
        text = SCRATCH_HEAD + "\n" + SCRATCH_KEEP
        if f.exists() and (f.read_text() == text or not f.read_text().startswith(SCRATCH_HEAD)):
            return
        f.write_text(text)
    except OSError:
        pass


@dataclass
class Project:
    root: Path
    name: str

    @property
    def work(self) -> Path:
        return self.root / "build" / "sch"

    def make_work(self) -> Path:
        """build/sch made for writing, with build/.gitignore. Only a writer
        calls this: `work` wrote the .gitignore on every read, and a build
        reading a pasted block's own sheet wrote one into the library
        block (thermo)."""
        self.work.mkdir(parents=True, exist_ok=True)
        keep_scratch_out(self.root / "build")
        return self.work

    @property
    def docs(self) -> Path:
        return self.root / "docs"

    @property
    def card(self) -> Path:
        return self.root / "docs" / "card.json"      # the library block's card (card.py)

    @property
    def circuit(self) -> Path:
        d = self.docs / f"{self.name}.txt"
        return d if d.exists() or not (self.root / f"{self.name}.txt").exists() else self.root / f"{self.name}.txt"

    @property
    def pdf(self) -> Path:
        return self.root / f"{self.name}.pdf"

    @property
    def bom(self) -> Path:
        return self.root / f"{self.name}-bom.xlsx"

    def target_dir(self, target: str) -> Path:
        return self.root / target

    def _placed(self, target: str, suffix: str) -> Path:
        """TARGET/NAME.suffix; the root copy while a design is untidied and only the root has one."""
        tidy = self.target_dir(target) / f"{self.name}{suffix}"
        old = self.root / f"{self.name}{suffix}"
        return old if old.exists() and not tidy.exists() else tidy

    def sheet(self, target: str = "kicad") -> Path:
        return self._placed(target, SHEET_SUFFIX[target])

    def board(self, target: str = "kicad") -> Path:
        return self._placed(target, BOARD_SUFFIX[target])

    def untidy(self) -> list[Path]:
        """Target files still at the root: what `sch tidy` would move."""
        return [self.root / f"{self.name}{suf}" for suf in list(SHEET_SUFFIX.values()) + list(BOARD_SUFFIX.values())
                if (self.root / f"{self.name}{suf}").exists()]

    @property
    def layout(self) -> Path:
        return self.work / "layout.json"

    @property
    def review(self) -> Path:
        return self.work / "review.txt"

    @property
    def report(self) -> Path:
        return self.work / "report.txt"

    @property
    def svg(self) -> Path:
        return self.work / f"{self.name}.svg"

    @property
    def tiles(self) -> Path:
        return self.work / "tiles"


def _root_of(folder: Path) -> Path:
    """A target folder, docs/, or build/<tool>/ resolves to the design folder above it."""
    if folder.name in TARGETS or folder.name == "docs":
        return folder.parent
    if folder.parent.name == "build":
        return folder.parent.parent
    return folder


def _circuit_in(root: Path) -> list[Path]:
    """The .txt files under root that are circuit files. With several, only
    those that carry a `plan` line (build refuses a circuit file without):
    board-review's sections.txt, near-lines.txt and the sim benches have none
    (keys-mini, thermo)."""
    txts = sorted(f for f in list(root.glob("docs/*.txt")) + list(root.glob("*.txt")) if not f.name.endswith((".report.txt", ".review.txt")))
    if len(txts) > 1:
        txts = [f for f in txts if any(l.startswith("plan ") for l in f.read_text(errors="replace").splitlines())]
    return txts


def circuit_of(root: Path) -> Path | None:
    """The design's one circuit file: of several, the one whose stem has no
    dot (NAME.before-x.txt, NAME.pass2-levers.txt are copies; sch adopt
    moves them to build/stale/)."""
    txts = _circuit_in(root)
    if len(txts) > 1:
        txts = [t for t in txts if "." not in t.stem]
    return txts[0] if len(txts) == 1 else None


DESIGNS = Path(os.path.expanduser(os.environ.get("TOOLS_DESIGNS", "~/tools/designs")))


def registered() -> list[tuple[str, Path]]:
    """[(name, folder)] from ~/tools/designs: name | folder, # comments."""
    if not DESIGNS.exists():
        raise SystemExit(f"no {DESIGNS}: one line per design, name | folder")
    out = []
    for line in DESIGNS.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, folder = line.partition("|")
        if folder.strip():
            out.append((name.strip(), Path(os.path.expanduser(folder.strip()))))
    return out


def resolve(arg):
    """A design's registered name as its folder; any other argument as
    given. A path on disk wins over a name. Every verb goes through here:
    `sch pins svf4` looked for docs/svf4.txt after `sch status svf4`
    learned the name (svf run 4)."""
    if not isinstance(arg, (str, Path)) or not str(arg) or Path(arg).exists() or "/" in str(arg) \
            or not DESIGNS.exists():
        return arg
    return next((str(f) for n, f in registered() if n == str(arg)), arg)


def project(path: str | Path) -> Project:
    """From any of the design's files or its folder, or its registered name."""
    p = Path(resolve(path))
    if p.is_dir():
        root = p
        c = circuit_of(root)
        if not c and _root_of(p) != p:
            root = _root_of(p); c = circuit_of(root)
        if not c:
            txts = _circuit_in(root)
            raise SystemExit(f"{root}: {'no' if not txts else 'several'} circuit .txt here"
                             + (f" ({', '.join(t.name for t in txts)})" if txts else "") + "; name the file")
        return Project(root, c.stem)
    if p.suffix == ".txt" and p.is_file() and not any(l.startswith("plan ") for l in p.read_text(errors="replace").splitlines()):
        # a .txt that is not a circuit file (a brief, a bench, notes): the
        # design it sits in, by its own circuit file. power-buck's root
        # brief.txt was parsed as the circuit and status died
        c = circuit_of(_root_of(p.parent))
        if c is not None and c != p:
            return Project(_root_of(p.parent), c.stem)
    name = p.name
    for suf in (".layout.json", ".review.txt", ".report.txt", ".kicad_sch", ".kicad_pcb", ".txt", ".svg"):
        if name.endswith(suf):
            name = name[: -len(suf)]
            break
    else:
        name = p.stem
    root = _root_of(p.parent)
    if p.parent.name == "sch" and p.parent.parent.name == "build" and name in ("layout", "review", "report"):
        c = circuit_of(root)
        name = c.stem if c else name
    return Project(root, name)
