# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`pcb package DESIGN` and `pcb repoint DESIGN`: a design on the shared
parts library, or carrying its own copy of it (the parts-library split;
).

The shared library is the parts repo's kicad/ (parts_cache.kicad_dir(),
what KiCad's PARTS_LIB names): PARTS.kicad_sym, PARTS.pretty, PARTS.3dshapes.

repoint (the migration): a design that carries PARTS.pretty and PARTS.3dshapes
beside its board is pointed at the shared library instead. Per project
folder (a .kicad_pro and the board and sheets beside it):
  - model lines: only the prefix ${KIPRJMOD}/PARTS.3dshapes/ becomes
    ${PARTS_LIB}/PARTS.3dshapes/, file names as they are; every other prefix
    (${KIPRJMOD}/3d, lfo.3dshapes, kicad-embed, ${KICAD*_3DMODEL_DIR}, a
    converter's own) is left alone. Every local STEP is first compared
    with the shared one by bytes: one the shared library lacks, or holds
    different, is a decision for the designer, and the design is not changed.
  - one footprint per part: a board footprint's lib_id and a sheet
    symbol's Footprint field, PARTS:<shared name>, become PARTS:<the part's own
    footprint> (parts_cache.footprint_name of its MPN, else its LCSC id's
    folder) when the shared PARTS.pretty has that file; otherwise reported
    and left. Footprint geometry is never pulled from the library into the
    board (review B6); each instance is compared with the part's own
    (pcb/fpgeom.py, the drift report's R1-R5):
      R2 pads that fit the part's own by a translation alone (a library
         re-origined on a shaft or a plug face) are re-origined: the anchor
         moves by the shift, turned with the footprint, and every local
         coordinate and the model offset by its opposite, so nothing moves
         on the page; refused, and the design left, unless every pad,
         graphic, text, zone and model origin stands within 1 um;
      R1 the first PARTS model line names the part's own STEP when the two
         files' sha256 and the offset, scale and rotate agree (after R2),
         else it is kept, prefix only, and reported; a footprint with no
         model gets the part's own line;
      R5 copper, mask, paste, outline, zone or pad-type differences that
         remain are "board finding" rows: the board keeps its copper.
  - R3 design-local variants (pcb/pcb/repoint-variants.csv, or --variants):
    a listed ref keeps its design's own footprint as PARTS-variants:<name>,
    copied into kicad/PARTS-variants.pretty (its models on ${PARTS_LIB}) before
    PARTS.pretty goes, with an fp-lib-table row on ${KIPRJMOD}/PARTS-variants.pretty;
    package leaves it alone.
  - fp-lib-table: a row on ${KIPRJMOD}/PARTS.pretty goes to
    ${PARTS_LIB}/PARTS.pretty, and a PARTS row is added if there is none;
    sym-lib-table: the PARTS row ${PARTS_LIB}/PARTS.kicad_sym added if missing; the
    design's own ${KIPRJMOD}/PARTS.kicad_sym row and file stay (review H7).
  - PARTS.pretty and PARTS.3dshapes are deleted only once all of that is
    written and every model on every board resolves against the shared
    library; kicad/parts.lock records the parts repo commit.
  Refused while KiCad runs, or has the design open (a .lck beside it).
  --dry-run writes nothing and reports one CSV row per change and per
  problem. A second run changes nothing.

package (the inverse): every footprint and STEP the boards use, copied
from the shared library into the design's PARTS.pretty and PARTS.3dshapes; the
board's ${PARTS_LIB}/PARTS.3dshapes lines become ${KIPRJMOD}/PARTS.3dshapes and
the fp-lib-table's PARTS.pretty rows ${KIPRJMOD}/PARTS.pretty; then proved:
every model resolves with PARTS_LIB pointing nowhere. PARTS.kicad_sym and the
symbol table are never touched.

Boards: the .kicad_pcb beside a .kicad_pro of the same name. build/,
_restore_backup*/, *-backups/ and .claude/worktrees are skipped.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import fpgeom
from .kicad import parts_cache

SHARED_PREFIX = "${PARTS_LIB}/PARTS.3dshapes/"
LOCAL_PREFIX = "${KIPRJMOD}/PARTS.3dshapes/"
PARTS_FP_URI = "${PARTS_LIB}/PARTS.pretty"
LOCAL_FP_URI = "${KIPRJMOD}/PARTS.pretty"
PARTS_SYM_URI = "${PARTS_LIB}/PARTS.kicad_sym"
LOCAL_SYM_URI = "${KIPRJMOD}/PARTS.kicad_sym"
PARTS_DESCR = "Parts library: every part filed by `parts get`"
COLUMNS = ["design", "file", "ref", "old", "new", "class", "action", "problem"]


# ---------------------------------------------------------------- s-expression spans

_TOK = re.compile(r'"(?:\\.|[^"\\])*"|[()]')
_STR = re.compile(r'"((?:\\.|[^"\\])*)"')


def _kids(text: str, a: int):
    """(start, end, head) of every direct child list of the node opening at text[a]."""
    depth, s = 0, 0
    for m in _TOK.finditer(text, a):
        t = m.group()
        if t == "(":
            depth += 1
            if depth == 2:
                s = m.start()
        elif t == ")":
            if depth == 2:
                h = re.match(r"\(\s*([^\s()\"]+)", text[s:s + 80])
                yield s, m.end(), h.group(1) if h else ""
            depth -= 1
            if depth == 0:
                return


def _first_str(text: str, a: int, b: int):
    """(value, start, end) of the first quoted string inside text[a:b], the quotes excluded; None without one."""
    m = _STR.search(text, a, b)
    return (m.group(1), m.start(1), m.end(1)) if m else None


def _props(text: str, a: int, b: int) -> dict[str, tuple[str, int, int]]:
    """{name: (value, start, end)} of a node's direct (property "NAME" "VALUE" ...) children."""
    out = {}
    for s, e, h in _kids(text, a):
        if h != "property":
            continue
        ms = list(_STR.finditer(text, s, e))[:2]
        if len(ms) == 2:
            out[ms[0].group(1)] = (ms[1].group(1), ms[1].start(1), ms[1].end(1))
    return out


def _models(text: str, a: int):
    """(path, start, end) of each (model "PATH" ...) directly under the node at text[a]."""
    for s, e, h in _kids(text, a):
        if h == "model":
            v = _first_str(text, s, e)
            if v:
                yield v


def _apply(text: str, edits: list[tuple[int, int, str]]) -> str:
    out, last = [], 0
    for s, e, new in sorted(edits):
        out += [text[last:s], new]
        last = e
    return "".join(out) + text[last:]


# ---------------------------------------------------------------- design folders

def _skipped_dir(p: Path) -> bool:
    n = p.name
    return (n == "build" or n.startswith("_restore_backup") or n.endswith("-backups") or n in (".git", "PARTS.pretty", "PARTS.3dshapes")
            or (n == "worktrees" and p.parent.name == ".claude"))


def projects(design: Path) -> list[Path]:
    """Every project folder (one holding a .kicad_pro) under DESIGN, skipped folders left out."""
    design = Path(design).resolve()
    out = []
    for root, dirs, files in os.walk(design):
        r = Path(root)
        dirs[:] = sorted(d for d in dirs if not _skipped_dir(r / d))
        if any(f.endswith(".kicad_pro") for f in files):
            out.append(r)
    return out


def boards(folder: Path) -> tuple[list[Path], list[Path]]:
    """(design boards, other .kicad_pcb) in a project folder: a design board has a .kicad_pro of its name."""
    keep, other = [], []
    for b in sorted(folder.glob("*.kicad_pcb")):
        (keep if b.with_suffix(".kicad_pro").is_file() else other).append(b)
    return keep, other


def sheets(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.kicad_sch"))


def kicad_running() -> list[str]:
    """The KiCad processes on this machine (the app, pcbnew, eeschema), never kicad-cli."""
    try:
        r = subprocess.run(["pgrep", "-fl", r"/Contents/MacOS/(kicad|pcbnew|eeschema)( |$)"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def open_locks(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.lck"))


# ---------------------------------------------------------------- lib tables

_ROW = re.compile(r'\(lib\s*\(name\s*"([^"]*)"\)\s*\(type\s*"[^"]*"\)\s*\(uri\s*"([^"]*)"\)')


def table_rows(text: str) -> list[tuple[str, str, int, int]]:
    """(name, uri, uri start, uri end) for every row of a lib table."""
    return [(m.group(1), m.group(2), m.start(2), m.end(2)) for m in _ROW.finditer(text)]


def _add_row(text: str | None, kind: str, uri: str, name: str = "PARTS", descr: str = PARTS_DESCR) -> str:
    row = f'  (lib (name "{name}")(type "KiCad")(uri "{uri}")(options "")(descr "{descr}"))\n'
    if not text:
        return f"({kind}_lib_table\n  (version 7)\n{row})\n"
    end = text.rstrip().rfind(")")
    head = text[:end]
    if not head.endswith("\n"):
        head += "\n"
    return head + row + text[end:]


def _retable(text: str | None, kind: str, frm: str, to: str, add_parts: str | None) -> tuple[str | None, list[tuple[str, str, str]]]:
    """(new text, [(row name, old uri, new uri)]): rows on `frm` moved to `to`, and a PARTS row on `add_parts` added when none is named PARTS."""
    changes, edits = [], []
    rows = table_rows(text or "")
    for name, uri, s, e in rows:
        if uri == frm:
            edits.append((s, e, to))
            changes.append((name, uri, to))
    new = _apply(text, edits) if text else text
    if add_parts and not any(n == "PARTS" for n, *_ in rows):
        new = _add_row(new, kind, add_parts)
        changes.append(("PARTS", "", add_parts))
    return new, changes


# ---------------------------------------------------------------- footprints

class Parts:
    """A part's own footprint name, from a footprint's or symbol's MPN and LCSC fields."""

    def __init__(self):
        self.pc = parts_cache()
        self._lcsc: dict[str, str] | None = None

    def lcsc_index(self) -> dict[str, str]:
        if self._lcsc is None:
            self._lcsc = {}
            base = Path(self.pc.root())
            if base.is_dir():
                for d in sorted(base.iterdir()):
                    pj = d / "part.json"
                    if pj.is_file():
                        try:
                            lc = (json.loads(pj.read_text(encoding="utf-8")).get("lcsc_id") or "").strip().upper()
                        except (OSError, ValueError):
                            continue
                        if lc:
                            self._lcsc.setdefault(lc, d.name)
        return self._lcsc

    def part(self, mpn: str, lcsc: str) -> str | None:
        """The filed part's folder name: by MPN, else by LCSC id; None when neither is filed."""
        mpn, lcsc = (mpn or "").strip(), (lcsc or "").strip().upper()
        if mpn and os.path.isdir(self.pc.cached(mpn)):
            return self.pc.dirname(mpn)
        if lcsc:
            return self.lcsc_index().get(lcsc)
        return None

    def footprint(self, mpn: str, lcsc: str) -> str | None:
        p = self.part(mpn, lcsc)
        return self.pc.footprint_name(p) if p else None


_FORMAT_KEYS = ("version", "generator", "generator_version", "duplicate_pad_numbers_are_jumpers", "embedded_fonts",
                "embedded_files", "tedit", "uuid", "tstamp")


def _norm(text: str, level: int) -> str:
    """A .kicad_mod's text with what each drift class allows taken out: 1 the model prefix,
    2 the format keys too, 3 the identity too (name, properties, the model's file name)."""
    t = text.replace(LOCAL_PREFIX, SHARED_PREFIX)
    if level >= 2:
        a = t.index("(")
        edits = [(s, e, "") for s, e, h in _kids(t, a) if h in _FORMAT_KEYS]
        t = _apply(t, edits)
        t = re.sub(r'\((?:uuid|tstamp)\s+"?[^()"]*"?\)', "", t)
    if level >= 3:
        a = t.index("(")
        edits = [(s, e, "") for s, e, h in _kids(t, a) if h in ("property", "fp_text")]
        for _p, s, e in _models(t, a):
            edits.append((s, e, "MODEL"))
        n = _first_str(t, a, len(t))
        if n:
            edits.append((n[1], n[2], "NAME"))
        t = _apply(t, edits)
    return re.sub(r"\s+", " ", t).strip()


def drift(local: Path, shared: Path) -> str:
    """How a design's PARTS.pretty footprint differs from the shared one: same, path, format, identity or geometry."""
    try:
        a, b = local.read_text(encoding="utf-8"), shared.read_text(encoding="utf-8")
    except OSError:
        return ""
    if a == b:
        return "same"
    for level, name in ((1, "path"), (2, "format"), (3, "identity")):
        try:
            if _norm(a, level) == _norm(b, level):
                return name
        except ValueError:
            return "geometry"
    return "geometry"


# ---------------------------------------------------------------- the report

@dataclass
class Project:
    folder: Path
    design: str
    rows: list[dict] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    writes: dict[Path, str] = field(default_factory=dict)          # path -> new text
    copies: list[tuple[Path, Path]] = field(default_factory=list)  # (src, dst)
    boards: list[Path] = field(default_factory=list)

    def row(self, file="", ref="", old="", new="", cls="", action="", problem="", block=False):
        self.rows.append({"design": self.design, "file": file, "ref": ref, "old": old, "new": new,
                          "class": cls, "action": action, "problem": problem})
        if block:
            self.blocked.append(f"{file} {ref} {problem}".strip())


def write_csv(rows: list[dict], out) -> None:
    w = csv.DictWriter(out, fieldnames=COLUMNS)
    w.writeheader()
    for r in rows:
        w.writerow(r)


def _md5(path: Path, cache: dict) -> str | None:
    if path not in cache:
        try:
            cache[path] = hashlib.md5(path.read_bytes()).hexdigest()
        except OSError:
            cache[path] = None
    return cache[path]


# ---------------------------------------------------------------- repoint

VARIANTS = Path(__file__).with_name("repoint-variants.csv")
VARIANT_NICK = "PARTS-variants"
VARIANT_URI = "${KIPRJMOD}/PARTS-variants.pretty"
VARIANT_DESCR = "this design's own variants of shared parts (pcb repoint, R3)"


def load_variants(path: Path | None = None) -> list[dict]:
    """The design-local variants (R3): rows of folder (the project folder, matched by the end of its
    path), ref, footprint (its name in the design's own PARTS.pretty). '#' lines are comments."""
    p = Path(path) if path else VARIANTS
    if not p.is_file():
        if path:
            raise SystemExit(f"pcb repoint: no variants list {p}")
        return []
    with p.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if line.strip() and not line.lstrip().startswith("#")))
    bad = [r for r in rows if not (r.get("folder") and r.get("ref") and r.get("footprint"))]
    if bad:
        raise SystemExit(f"pcb repoint: {p}: a row needs folder, ref and footprint: {bad[0]}")
    return rows


def _variants_here(folder: Path, variants: list[dict]) -> dict[str, str]:
    """{ref: old footprint name} the variants list names for this project folder."""
    f = Path(folder).resolve().as_posix().rstrip("/")
    out = {}
    for r in variants:
        want = os.path.expanduser(r["folder"]).strip().rstrip("/")
        if f == want or f.endswith("/" + want.lstrip("/")):
            out[r["ref"].strip()] = r["footprint"].strip()
    return out


class Shared:
    """The shared library's footprints (parsed with their places) and STEP hashes, read once."""

    def __init__(self, shared: Path):
        self.shared = shared
        self._fp: dict[str, tuple | None] = {}
        self._sha: dict[str, str | None] = {}

    def footprint(self, name: str):
        """(text, node) of PARTS.pretty/<name>.kicad_mod, None when absent."""
        if name not in self._fp:
            p = self.shared / "PARTS.pretty" / f"{name}.kicad_mod"
            if p.is_file():
                t = p.read_text(encoding="utf-8")
                self._fp[name] = (t, fpgeom.parse(t, t.index("(")))
            else:
                self._fp[name] = None
        return self._fp[name]

    def sha(self, step: str) -> str | None:
        if step not in self._sha:
            try:
                self._sha[step] = hashlib.sha256((self.shared / "PARTS.3dshapes" / step).read_bytes()).hexdigest()
            except OSError:
                self._sha[step] = None
        return self._sha[step]


def _gs_step(path: str) -> str | None:
    for pre in (LOCAL_PREFIX, SHARED_PREFIX):
        if path.startswith(pre):
            return path[len(pre):]
    return None


def _xyz(v) -> str:
    return "(" + ", ".join(fpgeom.fmt(x) for x in v) + ")"


def _model_text(lib_text: str, node, indent: str) -> str:
    """A library footprint's (model ...) node re-indented to sit among a board footprint's children."""
    raw = lib_text[node.s:node.e]
    nl = lib_text.rfind("\n", 0, node.s)
    lib_ind = lib_text[nl + 1:node.s] if nl >= 0 and not lib_text[nl + 1:node.s].strip() else ""
    lines = raw.split("\n")
    return "\n".join([lines[0]] + [indent + (ln[len(lib_ind):] if ln.startswith(lib_ind) else ln.lstrip()) for ln in lines[1:]])


def _child_indent(text: str, fp) -> str:
    last = [c for c in fp[1:] if isinstance(c, list)]
    if not last:
        return "\t\t"
    c = last[-1]
    nl = text.rfind("\n", 0, c.s)
    ind = text[nl + 1:c.s]
    return ind if nl >= 0 and not ind.strip() else " "


def plan_repoint(folder: Path, design_label: str, shared: Path, parts: Parts, hashes: dict,
                 variants: list[dict] | None = None, lib: Shared | None = None) -> Project:
    """Everything repoint would do in one project folder, in memory; nothing written."""
    P = Project(folder, design_label)
    lib = lib or Shared(shared)
    fp_rows = table_rows((folder / "fp-lib-table").read_text(encoding="utf-8")) if (folder / "fp-lib-table").is_file() else []
    parts_nicks = {"PARTS"} | {n for n, u, *_ in fp_rows if u in (LOCAL_FP_URI, PARTS_FP_URI)}
    local_pretty, local_shapes = folder / "PARTS.pretty", folder / "PARTS.3dshapes"
    here = _variants_here(folder, variants or [])
    used_variants: set[str] = set()
    cls_cache: dict[tuple[str, str], str] = {}

    def fp_class(old_name: str, new_name: str) -> str:
        k = (old_name, new_name)
        if k not in cls_cache:
            loc = local_pretty / f"{old_name}.kicad_mod"
            sh = shared / "PARTS.pretty" / f"{new_name}.kicad_mod"
            if not sh.is_file():
                sh = shared / "PARTS.pretty" / f"{old_name}.kicad_mod"
            cls_cache[k] = drift(loc, sh) if loc.is_file() and sh.is_file() else ("no local copy" if not loc.is_file() else "not in shared")
        return cls_cache[k]

    def variant(file: str, ref: str, lib_id: str, span) -> tuple | None:
        """R3: a listed ref keeps its design's own footprint, as PARTS-variants:<name>."""
        nick, _, name = lib_id.partition(":")
        if ref not in here or nick not in parts_nicks or name != here[ref]:
            return None
        used_variants.add(name)
        new = f"{VARIANT_NICK}:{name}"
        P.row(file, ref, lib_id, new, "variant", "variant", "design-local variant (repoint-variants list): kept as drawn")
        return (span[0], span[1], new)

    def rename(file: str, ref: str, lib_id: str, mpn: str, lcsc: str, span, cls: str | None = None) -> tuple | None:
        nick, _, name = lib_id.partition(":")
        if nick not in parts_nicks or not name:
            return None
        want = parts.footprint(mpn, lcsc)
        if want is None:
            P.row(file, ref, lib_id, "", cls or fp_class(name, name), "leave",
                  f"no filed part for MPN {mpn or '-'} / LCSC {lcsc or '-'}")
            return None
        new = f"PARTS:{want}"
        if new == lib_id:
            return None
        if not (shared / "PARTS.pretty" / f"{want}.kicad_mod").is_file():
            P.row(file, ref, lib_id, new, cls or fp_class(name, want), "leave", f"no such footprint in the shared PARTS.pretty: {want}")
            return None
        P.row(file, ref, lib_id, new, cls or fp_class(name, want), "rename")
        return (span[0], span[1], new)

    def one_footprint(bname: str, text: str, s: int, e: int, edits: list, named_steps: set) -> None:
        fp = fpgeom.parse(text, s)
        libid = _first_str(text, s, e)
        pr = _props(text, s, e)
        ref = pr.get("Reference", ("",))[0]
        mpn, lcsc = pr.get("MPN", ("",))[0], pr.get("LCSC", ("",))[0]
        own = None                      # the part's own footprint, when this instance is (or becomes) it
        res = None
        if libid:
            ed = variant(bname, ref, libid[0], libid[1:])
            if ed:
                edits.append(ed)
            else:
                nick, _, name = libid[0].partition(":")
                want = parts.footprint(mpn, lcsc) if nick in parts_nicks and name else None
                lt = lib.footprint(want) if want else None
                if lt is not None:
                    try:
                        res = fpgeom.compare(fp, lt[1])
                    except ValueError as why:
                        P.row(bname, ref, libid[0], "", "", "leave", f"footprint not compared: {why}", True)
                        return
                ed = rename(bname, ref, libid[0], mpn, lcsc, libid[1:], res["class"] if res else None)
                if ed:
                    edits.append(ed)
                if lt is not None and (ed or name == want):
                    own = (want, lt)
        shifted = False
        if own and res:
            want, (lt_text, lt_node) = own
            d = res["shift"]
            if d:
                ed, worst, why = fpgeom.reorigin(text, fp, d)
                if why:
                    P.row(bname, ref, f"PARTS:{want}", "", res["class"], "leave",
                          f"re-origin refused ({d[0]:+.4f}, {d[1]:+.4f}) mm: {why}", True)
                else:
                    edits.extend(ed)
                    shifted = True
                    P.row(bname, ref, f"origin ({d[0]:+.4f}, {d[1]:+.4f}) mm from the part's", "the part's origin", res["class"],
                          "re-origin", f"pads fit by translation alone; every pad, graphic, text, zone and model origin within "
                                       f"{worst * 1000:.4f} um of where it stood")
            if res["copper"]:
                P.row(bname, ref, f"PARTS:{want}", "", res["class"], "board finding",
                      "copper differs from the part's own footprint: " + "; ".join(res["copper"][:8])
                      + (f" (+{len(res['copper']) - 8})" if len(res["copper"]) > 8 else ""))
        # the model lines (R1)
        brd_models = fpgeom.model_lines(fp)
        lm = None
        if own:
            lms = [m for m in fpgeom.model_lines(own[1][1]) if m["path"].startswith(SHARED_PREFIX)]
            lm = lms[0] if lms else None
        if own and lm and not brd_models:
            if res and res["shift"] and not shifted:
                P.row(bname, ref, "", lm["path"], res["class"], "leave",
                      "the board has no model and its origin is not the part's: no model added")
            else:
                ind = _child_indent(text, fp)
                last = [c for c in fp[1:] if isinstance(c, list)][-1]
                edits.append((last.e, last.e, "\n" + ind + _model_text(own[1][0], lm["node"], ind)))
                named_steps.add(lm["path"][len(SHARED_PREFIX):])
                P.row(bname, ref, "", lm["path"], res["class"] if res else "", "add model",
                      f"the board had no model line; the part's own added (offset {_xyz(lm['offset'])})")
        back = fpgeom.on_back(fp)
        for i, m in enumerate(brd_models):
            path = m["path"]
            f = _gs_step(path)
            if f is None:
                continue                                   # ${KIPRJMOD}/3d, lfo.3dshapes, ${KICAD*_3DMODEL_DIR}...: left alone
            final = f
            if i == 0 and own and lm:
                lf = lm["path"][len(SHARED_PREFIX):]
                off = fpgeom.model_offset_after(m["offset"], res["shift"], back) if shifted else m["offset"]
                why = []
                for k, have in (("offset", off), ("scale", m["scale"]), ("rotate", m["rotate"])):
                    if any(abs(a - b) > 5e-4 for a, b in zip(have, lm[k])):
                        why.append(f"{k} board {_xyz(have)}, part's own {_xyz(lm[k])}")
                if f != lf:
                    hb, hl = lib.sha(f), lib.sha(lf)
                    if hb is None or hl is None:
                        why.append(f"no STEP to compare ({f if hb is None else lf} not in the shared PARTS.3dshapes)")
                    elif hb != hl:
                        why.append(f"{f} and {lf} are different STEPs (sha256)")
                if why:
                    P.row(bname, ref, path, SHARED_PREFIX + lf, res["class"] if res else "", "leave",
                          "model line kept, prefix only: " + "; ".join(why))
                elif f != lf:
                    final = lf
                    P.row(bname, ref, path, SHARED_PREFIX + lf, res["class"] if res else "", "model",
                          f"the part's own STEP (sha256 the same as {f}), offset/scale/rotate kept")
            new = SHARED_PREFIX + final
            named_steps.add(f)
            if path.startswith(LOCAL_PREFIX):
                loc, sh = local_shapes / f, shared / "PARTS.3dshapes" / f
                problem, block = "", False
                if not sh.is_file():
                    problem, block = ("local STEP not in the shared library" if loc.is_file() else "no such STEP, here or shared"), True
                elif loc.is_file() and _md5(loc, hashes) != _md5(sh, hashes):
                    problem, block = "local STEP differs from the shared one", True
                elif not loc.is_file():
                    problem = "no local copy (no body here before); the shared one will show"
                P.row(bname, ref, path, new, "path", "leave" if block else "rewrite", problem, block)
            if new != path:
                s_, e_ = m["node"].sp[1]
                edits.append((s_, e_, new))

    design_boards, others = boards(folder)
    P.boards = design_boards
    for o in others:
        P.row(o.name, action="skip", problem="not a design board (no .kicad_pro of its name); its model lines are left")
    named_steps: set[str] = set()
    for b in design_boards:
        text = b.read_text(encoding="utf-8")
        a = text.index("(")
        edits: list = []
        for s, e, h in _kids(text, a):
            if h == "footprint":
                one_footprint(b.name, text, s, e, edits, named_steps)
        new_text = _apply(text, edits)
        if new_text != text:
            P.writes[b] = new_text
    for sh_ in sheets(folder):
        text = sh_.read_text(encoding="utf-8")
        a = text.index("(")
        edits = []
        for s, e, h in _kids(text, a):
            if h != "symbol":
                continue
            pr = _props(text, s, e)
            fpv = pr.get("Footprint")
            if not fpv or not fpv[0]:
                continue
            ref = pr.get("Reference", ("",))[0]
            ed = variant(sh_.name, ref, fpv[0], fpv[1:]) or \
                rename(sh_.name, ref, fpv[0], pr.get("MPN", ("",))[0], pr.get("LCSC", ("",))[0], fpv[1:])
            if ed:
                edits.append(ed)
        new_text = _apply(text, edits)
        if new_text != text:
            P.writes[sh_] = new_text
    # R3: each variant's own copy, out of PARTS.pretty before it goes; its models on the shared library
    for name in sorted(used_variants):
        src, dst = local_pretty / f"{name}.kicad_mod", folder / "PARTS-variants.pretty" / f"{name}.kicad_mod"
        if dst.is_file():
            continue
        if not src.is_file():
            P.row("PARTS-variants.pretty", "", name, "", "variant", "leave", "the variant's footprint is not in the design's PARTS.pretty", True)
            continue
        P.writes[dst] = src.read_text(encoding="utf-8").replace(f'"{LOCAL_PREFIX}', f'"{SHARED_PREFIX}')
        P.row("PARTS-variants.pretty", "", f"PARTS.pretty/{name}.kicad_mod", f"PARTS-variants.pretty/{name}.kicad_mod", "variant", "copy")
    # every local STEP, named by a board or not: one the shared library lacks or holds different is the designer's call
    if local_shapes.is_dir():
        for loc in sorted(p for p in local_shapes.iterdir() if p.is_file()):
            if loc.name in named_steps:
                continue
            sh = shared / "PARTS.3dshapes" / loc.name
            if not sh.is_file():
                P.row("PARTS.3dshapes", "", loc.name, "", "", "leave", "local STEP no board names, not in the shared library", True)
            elif _md5(loc, hashes) != _md5(sh, hashes):
                P.row("PARTS.3dshapes", "", loc.name, "", "", "leave", "local STEP no board names, differs from the shared one", True)
    if local_pretty.is_dir():
        for loc in sorted(local_pretty.glob("*.kicad_mod")):
            if not (shared / "PARTS.pretty" / loc.name).is_file() and loc.stem not in used_variants:
                P.row("PARTS.pretty", "", loc.stem, "", "local only", "delete",
                      "local-only footprint: the boards embed their own copy; the file goes with PARTS.pretty")
    # the tables
    for kind, frm, to, add in (("fp", LOCAL_FP_URI, PARTS_FP_URI, PARTS_FP_URI), ("sym", None, None, PARTS_SYM_URI)):
        t = folder / f"{kind}-lib-table"
        text = t.read_text(encoding="utf-8") if t.is_file() else None
        rows = table_rows(text or "")
        if kind == "sym" and any(n == "PARTS" and u != PARTS_SYM_URI for n, u, *_ in rows):
            P.row(t.name, "", "PARTS", "", "", "leave", "the sym-lib-table already names a PARTS row on another library; no PARTS row added")
            add = None
        new, changes = _retable(text, kind, frm or "\0", to or "", add)
        if kind == "fp" and used_variants and not any(n == VARIANT_NICK for n, *_ in table_rows(new or "")):
            new = _add_row(new, kind, VARIANT_URI, VARIANT_NICK, VARIANT_DESCR)
            changes.append((VARIANT_NICK, "", VARIANT_URI))
        for name, old, nu in changes:
            P.row(t.name, name, old, nu, "path", "rewrite" if old else "add")
        if new != text:
            P.writes[t] = new
    return P


def _check_models(P: Project, shared: Path, kiprjmod: Path, scratch: Path) -> list[str]:
    """Every model line of the new boards, resolved against the shared library: the ones that name no file."""
    from .kicad import _stock_models
    pc = parts_cache()
    bad = []
    for b in P.boards:
        text = P.writes.get(b) or b.read_text(encoding="utf-8")
        tmp = scratch / b.name
        tmp.write_text(text, encoding="utf-8")
        for raw, path in pc.board_models(str(tmp), parts_lib=str(shared), kiprjmod=str(kiprjmod)):
            if path is None:
                m = re.match(r"\$\{KICAD\d*_3DMODEL_DIR\}/(.+)$", raw)
                if m and any((d / m.group(1)).is_file() for d in _stock_models()):
                    continue
                if raw.startswith(LOCAL_PREFIX):          # still local: that line is blocked already
                    continue
                bad.append(f"{b.name}: {raw}")
        tmp.unlink()
    return bad


def _label(folder: Path, design: Path) -> str:
    try:
        rel = folder.relative_to(design.resolve().parent)
    except ValueError:
        rel = folder
    return str(rel)


def repoint(design: Path, dry_run: bool = False, report: Path | None = None, say=print, variants: Path | None = None) -> int:
    """`pcb repoint DESIGN`: see the module's words. 0 when every project folder was repointed (or, dry, read)."""
    import tempfile
    pc = parts_cache()
    pc.require_parts_repo()
    shared = Path(pc.kicad_dir())
    design = Path(design)
    if not design.is_dir():
        raise SystemExit(f"pcb repoint: {design} is not a folder")
    folders = projects(design)
    if not folders:
        raise SystemExit(f"pcb repoint: no .kicad_pro under {design}")
    running = kicad_running()
    parts, hashes, allrows, failed = Parts(), {}, [], 0
    vlist, lib = load_variants(variants), Shared(shared)
    for folder in folders:
        P = plan_repoint(folder, _label(folder, design), shared, parts, hashes, vlist, lib)
        locks = open_locks(folder)          # a dry run says so and goes on reading; a real one refuses
        if locks:
            P.row("", "", "", "", "", "refuse", "KiCad has the design open: " + ", ".join(l.name for l in locks), not dry_run)
        if running:
            P.row("", "", "", "", "", "refuse", f"KiCad is running ({len(running)} process(es)); close it first", not dry_run)
        with tempfile.TemporaryDirectory(prefix="pcb-repoint-") as td:
            for bad in _check_models(P, shared, folder, Path(td)):
                P.row(bad.split(":", 1)[0], "", bad.split(": ", 1)[1], "", "", "leave",
                      "model names no file after the repoint (no body)", True)
        has_local = (folder / "PARTS.pretty").is_dir() or (folder / "PARTS.3dshapes").is_dir()
        if has_local:
            P.row("", "", "PARTS.pretty, PARTS.3dshapes", "", "", "leave" if P.blocked else "delete",
                  "kept: the design needs a decision first" if P.blocked else "")
        allrows += P.rows
        n_fp = sum(1 for r in P.rows if r["action"] == "rename")
        n_fp_left = sum(1 for r in P.rows if r["action"] == "leave" and "footprint" in r["problem"])
        n_md = sum(1 for r in P.rows if r["action"] == "rewrite" and r["old"].startswith(LOCAL_PREFIX))
        drifts = {}
        for r in P.rows:
            if r["class"] and r["action"] in ("rename", "leave") and ":" in r["old"] and not r["old"].startswith("$"):
                drifts[r["class"]] = drifts.get(r["class"], 0) + 1
        acts = {}
        for r in P.rows:
            acts[r["action"]] = acts.get(r["action"], 0) + 1
        say(f"{P.design}: {len(P.boards)} board(s), {len(sheets(folder))} sheet(s); {n_md} model line(s) to ${{PARTS_LIB}}; "
            f"{n_fp} footprint name(s) to the part's own, {n_fp_left} left (no such footprint); "
            f"{acts.get('re-origin', 0)} re-origined, {acts.get('model', 0)} model(s) to the part's own STEP, "
            f"{acts.get('add model', 0)} model(s) added, {acts.get('variant', 0)} variant name(s), "
            f"{acts.get('board finding', 0)} board finding(s); "
            f"footprint drift: {', '.join(f'{k} {v}' for k, v in sorted(drifts.items())) or 'none'}")
        if P.blocked:
            failed += 1
            say(f"  not changed: {len(P.blocked)} problem(s) need a decision first:")
            for b in P.blocked[:12]:
                say(f"    {b}")
            if len(P.blocked) > 12:
                say(f"    ... (+{len(P.blocked) - 12}, in the report)")
            continue
        if dry_run:
            say(f"  dry run: {len(P.writes)} file(s) would change" + ("; PARTS.pretty and PARTS.3dshapes would go" if has_local else ""))
            continue
        if not P.writes and not has_local and (folder / "parts.lock").is_file():
            say("  already on the shared library: nothing to change")
            continue
        for path, text in P.writes.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        gone = [f"{b.name}: {raw}" for b in P.boards for raw, p in pc.board_models(str(b), parts_lib=str(shared)) if p is None
                and not _stock_ok(raw)]
        if gone:
            failed += 1
            say(f"  written, but {len(gone)} model(s) do not resolve against {shared}; PARTS.pretty and PARTS.3dshapes kept: " + "; ".join(gone[:8]))
            continue
        for sub in ("PARTS.pretty", "PARTS.3dshapes"):
            d = folder / sub
            if d.is_dir() and d.parent == folder:
                shutil.rmtree(d)
        lock = pc.write_parts_lock(str(folder), packaged=False)
        say(f"  repointed: {len(P.writes)} file(s) written; PARTS.pretty and PARTS.3dshapes deleted; {Path(lock).name} written")
    if report:
        report = Path(report)
        report.parent.mkdir(parents=True, exist_ok=True)
        with report.open("w", newline="", encoding="utf-8") as f:
            write_csv(allrows, f)
        say(f"report: {report} ({len(allrows)} row(s))")
    elif dry_run:
        buf = io.StringIO()
        write_csv(allrows, buf)
        sys.stdout.write(buf.getvalue())
    if dry_run:
        say("dry run: nothing written")
        return 0
    return 1 if failed else 0


def _stock_ok(raw: str) -> bool:
    from .kicad import _stock_models
    m = re.match(r"\$\{KICAD\d*_3DMODEL_DIR\}/(.+)$", raw)
    return bool(m and any((d / m.group(1)).is_file() for d in _stock_models()))


# ---------------------------------------------------------------- package

def package(design: Path, dry_run: bool = False, say=print) -> int:
    """`pcb package DESIGN`: see the module's words. 0 when every project folder is packaged and proved."""
    pc = parts_cache()
    pc.require_parts_repo()
    shared = Path(pc.kicad_dir())
    design = Path(design)
    if not design.is_dir():
        raise SystemExit(f"pcb package: {design} is not a folder")
    folders = projects(design)
    if not folders:
        raise SystemExit(f"pcb package: no .kicad_pro under {design}")
    running = kicad_running()
    nowhere = str(Path(design).resolve() / ".no-such-gs-lib")
    failed = 0
    for folder in folders:
        label = _label(folder, design)
        problems = []
        if open_locks(folder):
            problems.append("KiCad has the design open: " + ", ".join(l.name for l in open_locks(folder)))
        if running and not dry_run:
            problems.append(f"KiCad is running ({len(running)} process(es)); close it first")
        writes: dict[Path, str] = {}
        fps: set[str] = set()
        steps: set[str] = set()
        design_boards, others = boards(folder)
        for o in others:
            say(f"{label}: {o.name} skipped (no .kicad_pro of its name)")
        fp_rows = table_rows((folder / "fp-lib-table").read_text(encoding="utf-8")) if (folder / "fp-lib-table").is_file() else []
        parts_nicks = {"PARTS"} | {n for n, u, *_ in fp_rows if u in (LOCAL_FP_URI, PARTS_FP_URI)}
        for b in design_boards:
            text = b.read_text(encoding="utf-8")
            a = text.index("(")
            edits = []
            for s, e, h in _kids(text, a):
                if h != "footprint":
                    continue
                lib = _first_str(text, s, e)
                if lib:
                    nick, _, name = lib[0].partition(":")
                    if nick in parts_nicks and name:
                        fps.add(name)
                for path, ms, me in _models(text, s):
                    if path.startswith(SHARED_PREFIX):
                        f = path[len(SHARED_PREFIX):]
                        steps.add(f)
                        edits.append((ms, me, LOCAL_PREFIX + f))
            new = _apply(text, edits)
            if new != text:
                writes[b] = new
        copies: list[tuple[Path, Path]] = []
        missing_fp = []
        for name in sorted(fps):
            src = shared / "PARTS.pretty" / f"{name}.kicad_mod"
            dst = folder / "PARTS.pretty" / src.name
            if not src.is_file():
                if not dst.is_file():
                    missing_fp.append(name)
                continue
            mod = src.read_text(encoding="utf-8")
            for path, *_ in _models(mod, mod.index("(")):
                if path.startswith(SHARED_PREFIX):
                    steps.add(path[len(SHARED_PREFIX):])
            writes[dst] = mod.replace(f'"{SHARED_PREFIX}', f'"{LOCAL_PREFIX}')
        for f in sorted(steps):
            src, dst = shared / "PARTS.3dshapes" / f, folder / "PARTS.3dshapes" / f
            if src.is_file():
                copies.append((src, dst))
            elif not dst.is_file():
                problems.append(f"STEP {f} is not in the shared library ({src})")
        t = folder / "fp-lib-table"
        text = t.read_text(encoding="utf-8") if t.is_file() else None
        new, changes = _retable(text, "fp", PARTS_FP_URI, LOCAL_FP_URI, LOCAL_FP_URI)
        if new != text:
            writes[t] = new
        # every model that is not a PARTS_LIB one must already resolve without PARTS_LIB
        for b in design_boards:
            for raw, p in pc.board_models(str(b), parts_lib=nowhere):
                if p is None and not raw.startswith(SHARED_PREFIX) and not _stock_ok(raw) and not raw.startswith(LOCAL_PREFIX):
                    problems.append(f"{b.name}: {raw} names no file")
                if raw.startswith(LOCAL_PREFIX) and p is None and not (shared / "PARTS.3dshapes" / raw[len(LOCAL_PREFIX):]).is_file():
                    problems.append(f"{b.name}: {raw} names no file here or shared")
                elif raw.startswith(LOCAL_PREFIX) and p is None:
                    copies.append((shared / "PARTS.3dshapes" / raw[len(LOCAL_PREFIX):], folder / "PARTS.3dshapes" / raw[len(LOCAL_PREFIX):]))
        say(f"{label}: {len(design_boards)} board(s); {len(fps)} footprint(s), {len(set(d for _, d in copies))} STEP(s) from {shared}; "
            f"{sum(1 for p in writes if p.suffix == '.kicad_pcb')} board(s) and "
            f"{'the fp-lib-table' if t in writes else 'no table'} {'to rewrite' if dry_run else 'rewritten'}"
            + (f"; {len(missing_fp)} footprint(s) not in the shared PARTS.pretty (the board keeps its own): {' '.join(missing_fp[:8])}" if missing_fp else ""))
        if problems:
            failed += 1
            say("  not packaged:")
            for p in problems[:16]:
                say(f"    {p}")
            continue
        if dry_run:
            continue
        for src, dst in copies:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        for path, text in writes.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        gone = [f"{b.name}: {raw}" for b in design_boards for raw, p in pc.board_models(str(b), parts_lib=nowhere) if p is None and not _stock_ok(raw)]
        if gone:
            failed += 1
            say(f"  written, but not self-contained: {len(gone)} model(s) need PARTS_LIB: " + "; ".join(gone[:8]))
            continue
        lock = pc.write_parts_lock(str(folder), packaged=True)
        say(f"  packaged and proved (every model resolves with PARTS_LIB={nowhere}); {Path(lock).name} written")
    if dry_run:
        say("dry run: nothing written")
    return 1 if failed else 0
