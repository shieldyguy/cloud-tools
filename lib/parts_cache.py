#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The parts cache — reading ~/parts/parts/<PART>/pins.md, and resolving limits.

Not a tool; nothing here prints. Import it:

    import os, sys
    sys.path.insert(0, os.path.expanduser("~/tools/lib"))      # tools' lib/; the parts live in ~/parts
    from parts_cache import root, dirname, load, TYPES, evaluate

A cached part is one directory holding a datasheet and a pin table a human
wrote from it. Everything in here either reads that table or arithmetic on it;
nothing decides whether a board is right.
"""

import os
import re

# ---------------------------------------------------------------- locations


def parts_repo():
    """The parts library (a cloud-parts view, `parts library import`), its own folder:
    parts/<MPN>/ and the KiCad library kicad/. $PARTS_REPO overrides;
    the default is ~/parts. Every tool finds the library through here."""
    return os.path.expanduser(os.environ.get("PARTS_REPO", "~/parts"))


def root():
    """Where the part folders live: $TOOLS_PARTS, else <parts repo>/parts.
    $TOOLS_PARTS stays the override for tests and fixtures."""
    env = os.environ.get("TOOLS_PARTS")
    return os.path.expanduser(env) if env else os.path.join(parts_repo(), "parts")


def kicad_dir():
    """The shared KiCad library (PARTS.kicad_sym, PARTS.pretty, PARTS.3dshapes):
    <parts repo>/kicad. KiCad's PARTS_LIB path variable names this folder, and
    every model a board names is ${PARTS_LIB}/PARTS.3dshapes/<file>."""
    return os.path.join(parts_repo(), "kicad")


def require_parts_repo():
    """The parts repo's path, or SystemExit with what to do when it is not
    checked out here. A missing library is said, never worked around."""
    repo = parts_repo()
    if not os.path.isdir(os.path.join(repo, "kicad")) or not os.path.isdir(os.path.join(repo, "parts")):
        raise SystemExit("no parts library at %s: `parts library import $CLOUD_PARTS --into %s`, then"
                         " PARTS_REPO=that folder" % (repo, repo))
    return repo


def footprint_name(part):
    """A part's own footprint in PARTS.pretty: the part's folder name, with ':'
    made '_' (KiCad reads ':' as the library separator in PARTS:NAME, and
    MMBT3904(RANGE:100-300) is a filed part). One footprint per part:
    a shared footprint carried its first filer's Value and model, and
    "Update from library" gave every later part that body. The STEP keeps the
    name it is filed under (model/ and PARTS.3dshapes); boards name those files,
    so they are never renamed."""
    return dirname(part).replace(":", "_")


def parts_lock():
    """What a design records it was built against: the parts repo's commit,
    and whether its checkout had uncommitted changes. A record, never a gate.
"""
    import subprocess
    repo = parts_repo()
    def git(*a):
        try:
            return subprocess.run(["git", "-C", repo] + list(a), capture_output=True,
                                  text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"repo": "parts library", "commit": git("rev-parse", "HEAD"),
            "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}


_STOCK_3D = ("/usr/share/kicad/3dmodels", "/usr/local/share/kicad/3dmodels")


def kicad_stock_3d():
    """KiCad's own 3D model folder. KiCad resolves any ${KICADn_3DMODEL_DIR}
    there, whatever n (common.cpp), so a board saved in KiCad 6 still finds
    stock bodies in 10; $KICAD_STOCK_3D overrides. None when not installed."""
    for p in (os.environ.get("KICAD_STOCK_3D"),) + _STOCK_3D:
        if p and os.path.isdir(p):
            return p
    return None


def _model_file(raw, folder, parts_lib=None):
    """One model line's file on this machine, or None: ${PARTS_LIB} is parts_lib
    (else kicad_dir()), ${KIPRJMOD} the board's folder, other ${VARS} the
    environment, ${KICADn_3DMODEL_DIR} any stock folder here."""
    if raw.startswith("kicad-embed:"):
        return raw
    stock = []
    def var(m):
        name = m.group(1)
        if name == "PARTS_LIB":
            return parts_lib or kicad_dir()
        if name == "KIPRJMOD":
            return folder
        if name in os.environ:
            return os.environ[name]
        if re.fullmatch(r"KICAD\d+_3DMODEL_DIR", name):
            stock.append(m.end())
            return kicad_stock_3d() or m.group(0)
        return m.group(0)
    path = re.sub(r"\$\{([A-Za-z0-9_]+)\}", var, raw)
    if not os.path.isabs(path):
        path = os.path.join(folder, path)
    if os.path.isfile(path):
        return path
    if stock:                          # a stock body in another KiCad's folder here
        rest = raw[stock[0]:].lstrip("/")
        for d in _STOCK_3D:
            if os.path.isfile(os.path.join(d, rest)):
                return os.path.join(d, rest)
    return None


def board_models(board, parts_lib=None, kiprjmod=None):
    """Every (model "...") a .kicad_pcb names, resolved on this machine:
    [(raw, path or None)]. ${PARTS_LIB} is kicad_dir() unless parts_lib is given,
    ${KIPRJMOD} the board's folder unless kiprjmod is given, other ${VARS} the environment. A STEP is
    first class: None means the board shows no body there, and
    the caller says so loudly. Shared by `parts models`, `pcb render` and
    `pcb package`."""
    folder = kiprjmod or os.path.dirname(os.path.abspath(board))
    text = open(board, encoding="utf-8", errors="replace").read()
    return [(raw, _model_file(raw, folder, parts_lib)) for raw in re.findall(r'\(model\s+"([^"]+)"', text)]


# ---------------------------------------------------------------- bodies: "it is never okay to not have model files" (the author, 12/14)

def _close(s, i):
    """Index just past the paren that opens at s[i]."""
    depth, q, j = 0, False, i
    while j < len(s):
        c = s[j]
        if q:
            if c == "\\":
                j += 1
            elif c == '"':
                q = False
        elif c == '"':
            q = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s)


def bodiless_by_design(attrs):
    """A footprint KiCad marks as nothing the assembler places: board_only
    (fiducials, logos, net ties) or out of both the BOM and the placement
    file (mounting holes, test points). Only these may have no 3D body."""
    a = set(attrs)
    return "board_only" in a or {"exclude_from_pos_files", "exclude_from_bom"} <= a


def board_bodies(board, parts_lib=None, kiprjmod=None):
    """Every footprint on a .kicad_pcb that KiCad's 3D viewer draws without
    a body: [(ref, footprint, why)], why "no model line" or "MODEL names no
    file". Footprints bodiless_by_design() are passed over; a DNP part is
    not (its body is drawn and checked like any other). Model paths resolve
    as board_models() resolves them, ${PARTS_LIB} the tools' own parts_lib."""
    folder = kiprjmod or os.path.dirname(os.path.abspath(board))
    text = open(board, encoding="utf-8", errors="replace").read()
    out = []
    for m in re.finditer(r'\n\t\((?:footprint|module) "([^"]*)"', text):
        a = m.start() + 1
        blk = text[a:_close(text, a + 1)]
        r = re.search(r'\(property "Reference" "([^"]*)"', blk) or re.search(r'\(fp_text reference "?([^"\s)]*)', blk)
        ref = r.group(1) if r else "?"
        at = re.search(r"\n\t\t\(attr ([^)]*)\)", blk)
        if bodiless_by_design(at.group(1).split() if at else ()):
            continue
        raws = re.findall(r'\(model\s+"([^"]+)"', blk)
        if not raws:
            out.append((ref, m.group(1), "no model line"))
            continue
        for raw in raws:
            if _model_file(raw, folder, parts_lib) is None:
                out.append((ref, m.group(1), "%s names no file" % raw))
    return out


def bodies_refusal(board, parts_lib=None, kiprjmod=None, limit=12):
    """'' when every part on the board has a body that resolves, else the
    refusal: each part by ref and footprint, and the fix."""
    gone = board_bodies(board, parts_lib=parts_lib, kiprjmod=kiprjmod)
    if not gone:
        return ""
    lines = ["%s %s: %s" % g for g in gone]
    old = any(w.startswith("${KIPRJMOD}/PARTS.3dshapes/") for _r, _f, w in gone)
    return ("%s: %d part(s) would show without a body in KiCad's 3D view, and it is never okay to not have model files (PARTS_LIB=%s): %s%s. "
            "Fix: a filed part's STEP by `parts model --fetch PART` (or `parts model PART --step FILE ...`), "
            "then the board's footprint updated from PARTS.pretty; any other footprint by `pcb models BOARD MAP --write`%s"
            % (os.path.basename(str(board)), len(gone), parts_lib or kicad_dir(), "; ".join(lines[:limit]),
               " ... (+%d)" % (len(lines) - limit) if len(lines) > limit else "",
               "; a ${KIPRJMOD}/PARTS.3dshapes line (a design from before the 11/13 library split) by `pcb repoint DESIGN`" if old else ""))


# ---------------------------------------------------------------- the machine's KiCad: its PARTS_LIB

KICAD_OLDEST = (10, 0)            # 9.0 is retired: its settings are left alone (`parts library register`)


def kicad_settings_root():
    """Where KiCad keeps a settings folder per version: ~/Library/Preferences/kicad
    on the Mac, $XDG_CONFIG_HOME/kicad (else ~/.config/kicad) on Linux.
    $KICAD_SETTINGS_ROOT overrides (tests)."""
    import sys
    if os.environ.get("KICAD_SETTINGS_ROOT"):
        return os.environ["KICAD_SETTINGS_ROOT"]
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Preferences/kicad")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")


def _version_key(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return None


def kicad_gs_lib_faults(parts_lib=None, root=None):
    """[(kicad_common.json, what its PARTS_LIB is, or None)] for every KiCad
    10.0-and-newer settings folder whose PARTS_LIB is not parts_lib (else
    kicad_dir()). Our verbs pass PARTS_LIB to kicad-cli themselves, so a stale
    one here shows only when the author opens KiCad: every PARTS body gone from the
    3D viewer (its settings named a library folder that has since moved). Empty when no KiCad settings are here."""
    import json
    root = root or kicad_settings_root()
    want = os.path.realpath(parts_lib or kicad_dir())
    out = []
    try:
        names = sorted(os.listdir(root), key=lambda v: _version_key(v) or ())
    except OSError:
        return out
    for v in names:
        k = _version_key(v)
        cj = os.path.join(root, v, "kicad_common.json")
        if not k or k < KICAD_OLDEST or not os.path.isfile(cj):
            continue
        try:
            with open(cj, encoding="utf-8") as f:
                have = ((json.load(f).get("environment") or {}).get("vars") or {}).get("PARTS_LIB")
        except (OSError, ValueError):
            have = None
        if not have or os.path.realpath(os.path.expanduser(have)) != want:
            out.append((cj, have))
    return out


HW_LIB_FIX = "parts library register --gs-lib"


def kicad_gs_lib_refusal(parts_lib=None, root=None):
    """'' when every KiCad here names the tools' PARTS_LIB, else what is wrong and the fix, in one line."""
    bad = kicad_gs_lib_faults(parts_lib, root)
    if not bad:
        return ""
    said = "; ".join("%s has %s" % (cj, ("PARTS_LIB=" + have) if have else "no PARTS_LIB") for cj, have in bad)
    return ("KiCad on this machine has the wrong PARTS_LIB, so it opens every board with no 3D bodies: %s; the tools use %s. "
            "Fix: quit KiCad first (it rewrites kicad_common.json on exit), then `%s`"
            % (said, parts_lib or kicad_dir(), HW_LIB_FIX))


def write_parts_lock(design_kicad_dir, packaged=False):
    """kicad/parts.lock in a design: the parts_lock() record, plus whether the
    design is packaged (carries its own PARTS.pretty and PARTS.3dshapes)."""
    import json, datetime
    rec = dict(parts_lock(), packaged=bool(packaged),
               written=datetime.date.today().isoformat())
    path = os.path.join(design_kicad_dir, "parts.lock")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2)
        f.write("\n")
    return path


def dirname(part):
    """Part number -> directory name. Slashes and spaces become underscores.

    LM5106MMX/NOPB -> LM5106MMX_NOPB. pins.md records the real one, so the
    mangling never has to be reversed.
    """
    return re.sub(r"[\\/ ]+", "_", part.strip())


def cached(part):
    """Path to this part's cache directory, whether or not it exists."""
    return os.path.join(root(), dirname(part))


def listing():
    """Every cached part, as [(part number, directory path)], by part number."""
    base = root()
    if not os.path.isdir(base):
        return []
    out = []
    for entry in sorted(os.listdir(base)):
        path = os.path.join(base, entry)
        if os.path.isfile(os.path.join(path, "pins.md")):
            part = load(path)
            out.append((part["part"], path))
    return sorted(out)


# ---------------------------------------------------------------- part.json

# A part filed by `parts get` holds, beside the human-written pins.md:
#
#     part.json          the parsed part record (lossless; lcsc id, mpn,
#                        package, symbol, footprint, 3D metadata)
#     symbol/symbol.svg  derived by `parts render`, for looking at
#     footprint/footprint.svg
#     model/<MPN>.step   the 3D model
#     export/            EDA files written from part.json by `parts export`
#
# The SVGs are derived; nothing reads them. part.json is what sch reads.

import json


def filed(part):
    """Path to part.json for this part number, or None."""
    path = os.path.join(cached(part), "part.json")
    return path if os.path.isfile(path) else None


def symbols():
    """Every filed part: [(part number, directory path)], by part number.
    Independent of pins.md: a part can be drawn before its envelope is
    written, and the other way round."""
    base = root()
    if not os.path.isdir(base):
        return []
    out = []
    for entry in sorted(os.listdir(base)):
        path = os.path.join(base, entry)
        pj = os.path.join(path, "part.json")
        if os.path.isfile(pj):
            with open(pj, encoding="utf-8") as f:
                d = json.load(f)
            out.append((d.get("mpn") or entry, path))
    return sorted(out)


def by_lcsc(lcsc):
    """Directory of the filed part with this LCSC id, or None."""
    want = lcsc.strip().upper()
    for _name, path in symbols():
        with open(os.path.join(path, "part.json"), encoding="utf-8") as f:
            if (json.load(f).get("lcsc_id") or "").upper() == want:
                return path
    return None


def model_rel(part):
    """What part.json's model_3d.step_file_path holds: the STEP relative to
    the part's folder, so the path means the same on every machine. An
    absolute ~/tools/parts/... path read on another
    Mac named nothing, and 644 of 662 faders parts lost their models."""
    return "model/%s.step" % dirname(part)


def model_file(path, d=None):
    """The STEP a filed part names, on this machine, or None when none is
    on disk. `path` is the part's folder, `d` its part.json (read when not
    given). A relative step_file_path is read against the folder; an
    absolute one is taken when it exists here, else by its file name in
    this folder's model/; last, any STEP in model/."""
    if d is None:
        pj = os.path.join(path, "part.json")
        d = json.load(open(pj, encoding="utf-8")) if os.path.isfile(pj) else {}
    sp = ((d or {}).get("model_3d") or {}).get("step_file_path") or ""
    cands = []
    if sp and not os.path.isabs(sp):
        cands.append(os.path.join(path, sp))
    elif sp:
        cands += [sp, os.path.join(path, "model", os.path.basename(sp))]
    for c in cands:
        if os.path.isfile(c):
            return c
    return step_path(path)


def step_path(path):
    """The filed STEP for a part directory, or None."""
    d = os.path.join(path, "model")
    if not os.path.isdir(d):
        return None
    for entry in sorted(os.listdir(d)):
        if entry.lower().endswith(".step"):
            return os.path.join(d, entry)
    return None


# ---------------------------------------------------------------- pins.md

# The closed set. Reviewing agents reason over these, so they must not drift:
# a new type nobody agreed on is a type nobody's rules cover.
TYPES = {
    "power_in", "power_out", "ground",
    "logic_in", "logic_out", "logic_od", "logic_io",
    "analog_in", "analog_out",
    "passive", "nc",
}

_COLUMNS = ["pin", "name", "type", "dir", "limit", "notes", "source"]


def _pin_numbers(cell):
    """'1' | '1,2' | '5-8' | '*' -> [1] | [1,2] | [5,6,7,8] | ['*']"""
    cell = cell.strip()
    if cell == "*":
        return ["*"]
    out = []
    for chunk in cell.split(","):
        chunk = chunk.strip()
        m = re.match(r"^(\d+)\s*-\s*(\d+)$", chunk)
        if m:
            out.extend(range(int(m.group(1)), int(m.group(2)) + 1))
        elif chunk.isdigit():
            out.append(int(chunk))
    return out


def _clean(cell):
    """Strip the markdown a human used for emphasis; keep the words."""
    return re.sub(r"\*\*|`", "", cell).strip()


def load(path):
    """Read one part directory into a dict. Never raises on bad content.

    Returns keys: part, title, path, datasheet, revision, package, extracted,
    supplies {symbol: pin}, rows [ {...} ], default (the '*' row or None),
    problems [str].

    `problems` is what `parts --check` prints. Parsing is deliberately
    forgiving so that a malformed table is reported rather than fatal --
    a cache you cannot read is a cache you cannot correct.
    """
    md_path = os.path.join(path, "pins.md")
    part = {"path": path, "part": os.path.basename(path), "title": "",
            "datasheet": "", "revision": "", "package": "", "extracted": "",
            "supplies": {}, "rows": [], "default": None, "problems": []}
    if not os.path.isfile(md_path):
        part["problems"].append("no pins.md")
        return part

    text = open(md_path, encoding="utf-8", errors="replace").read()
    lines = text.replace("\r\n", "\n").split("\n")

    for line in lines:
        stripped = line.strip()

        m = re.match(r"^#\s+(.*)$", stripped)
        if m and not part["title"]:
            head = m.group(1)
            for dash in (" — ", " -- ", " – "):
                if dash in head:
                    part["part"], part["title"] = [s.strip()
                                                   for s in head.split(dash, 1)]
                    break
            else:
                part["part"] = head.strip()
            continue

        m = re.match(r"^-\s*([A-Za-z ]+):\s*(.*)$", stripped)
        if m:
            key, value = m.group(1).strip().lower(), _clean(m.group(2))
            if key == "datasheet":
                part["datasheet"] = value
                # An explicit revision wins wherever it sits in the line, and
                # the case it is written in does not matter. One alternation
                # resolved by position used to decide this, so "SS52B THRU
                # SS520B ... Rev 2.0" recorded the part number as the revision
                # and `parts --check` passed it, a revision being present
                # (AO3400A and AMS1117-3.3 carried the same). A document
                # number -- DS12556, DocID11265, SNVSAH9B -- is the fallback,
                # and only when the line states no revision of its own.
                # The value has to look like a revision: a number, or a lone
                # letter with what follows it. Matching any word after "Rev"
                # reads the English out of the sentence -- "revised March 2021"
                # recorded as "revised", "revision letter not printed" as
                # "revision letter", on 14 filed parts (caught by diffing the
                # whole cache before and after).
                rev = (re.search(r"\bRev(?:ision)?\.?\s*(?:-\s*)?"
                                 r"(?:\d[A-Za-z0-9.-]*|[A-Za-z](?![A-Za-z])[0-9.-]*)",
                                 value, re.I)
                       or re.search(r"\bV\d+\.\d+", value))
                if rev:
                    part["revision"] = rev.group(0).strip().rstrip(".")
                else:
                    doc = re.search(r"[A-Z]{2,}\d{3,}[A-Z]?", value)
                    if doc:
                        part["revision"] = doc.group(0)
            elif key == "package":
                part["package"] = value
            elif key == "extracted":
                part["extracted"] = value
            elif key in ("supply pin", "supply pins"):
                # "1 (VDD)" or "1 (VDD), 2 (VS)"
                for num, sym in re.findall(r"(\d+)\s*\(\s*([A-Za-z0-9_+]+)\s*\)",
                                           value):
                    part["supplies"][sym.upper()] = int(num)
            continue

        if stripped.startswith("|"):
            cells = [_clean(c) for c in stripped.strip("|").split("|")]
            if len(cells) < 3:
                continue
            first = cells[0].lower()
            if first in ("pin", "") or set(cells[0]) <= {"-", ":", " "}:
                continue                              # header or rule row
            cells += [""] * (len(_COLUMNS) - len(cells))
            row = dict(zip(_COLUMNS, cells[:len(_COLUMNS)]))
            row["pins"] = _pin_numbers(row["pin"])
            row["type"] = row["type"].lower()
            row["dir"] = row["dir"].lower()
            if row["pins"] == ["*"]:
                part["default"] = row
            elif row["pins"]:
                part["rows"].append(row)
            else:
                part["problems"].append("row %r has no pin number" % cells[0])

    _follow_cross_references(part)

    if not part["datasheet"]:
        part["problems"].append("no datasheet line")
    elif not os.path.isfile(os.path.join(path, part["datasheet"].split("`")[0]
                                         .split(" ")[0])):
        part["problems"].append("datasheet file named but not present: %s"
                                % part["datasheet"].split(" ")[0])
    # A missing revision is not a problem.
    # 
    # Many sheets print none -- LCSC's copy of a Chinese maker's sheet rarely
    # does -- and requiring one only sent agents hunting for a string to put
    # there. The revision is still recorded when the line states one.
    if not part["extracted"]:
        part["problems"].append("no extracted date")
    for row in part["rows"] + ([part["default"]] if part["default"] else []):
        label = row["pin"] or "?"
        if not row["source"]:
            part["problems"].append("pin %s has no source citation" % label)
        if row["type"] not in TYPES:
            part["problems"].append("pin %s has type %r, not in the closed set"
                                    % (label, row["type"]))
        stray = [] if cross_reference(row.get("limit")) else stray_units(row.get("limit") or "")
        if stray:
            part["problems"].append(
                "pin %s: the limit cell carries %s; a limit is one voltage, or two "
                "joined by 'to' -- put it first and the rest in Notes"
                % (label, " and ".join(stray)))
    if not part["rows"] and not part["default"]:
        part["problems"].append("no pin rows")
    part["problems"] += _against_symbol(path, part)
    return part


# 'as pin 2', 'same as pin 3 (1IN+) — second channel': the cell names
# another row, it states no limit. Read as a limit it resolved to the pin
# number -- every second op-amp input at 2.0 V, every second output swinging
# 1 V (MCP6004T-I/SL, TLV9002IDDFR, SMDJ36CA).
_CROSS_REF = re.compile(r"^\s*(?:same\s+)?as\s+pin\s+(\d+)\b", re.I)


def cross_reference(cell):
    """'as pin 2' -> 2; a cell that states its own value -> None."""
    m = _CROSS_REF.match(_clean(cell or ""))
    return int(m.group(1)) if m else None


def _follow_cross_references(part):
    """Give a row that reads 'as pin N' the limit (and, when it too points,
    the notes) of pin N's row. The original cell is kept as `limit_ref`."""
    by_pin = {p: row for row in part["rows"] for p in row["pins"]}
    for row in part["rows"]:
        for field in ("limit", "notes"):
            target, seen = row, set()
            while cross_reference(target[field]) is not None:
                n = cross_reference(target[field])
                if n in seen or n not in by_pin:
                    target = None
                    break
                seen.add(n)
                target = by_pin[n]
            if target is row:
                continue
            if target is None:
                if field == "limit":
                    part["problems"].append(
                        "pin %s: the limit points at pin %s, which has no row "
                        "with a limit of its own" % (row["pin"], cross_reference(row[field])))
                continue
            if field == "limit":
                row["limit_ref"] = row["limit"]
            row[field] = target[field]


def _pin_key(s):
    return (0, int(s)) if s.isdigit() else (1, s)


def _pkg_family(text):
    """'VSSOP-10 (DGS)' -> ('VSSOP', 10); 'TSSOP-28_L9.7-W4.4' -> ('TSSOP', 28).
    None when the text names no family-and-count."""
    m = re.search(r"([A-Z]{2,})-?(\d{1,3})(?![0-9A-Z])", (text or "").upper())   # `_` ends a token too (JLC's SOD-123_L2.7)
    return (m.group(1), int(m.group(2))) if m else None


def _against_symbol(path, part):
    """pins.md held against the filed part.json (the symbol as filed).
    A pin the symbol does not have, a symbol pin with no row and no `*`
    row, a package family that differs: each is the poisoning case, a
    pinout read from the wrong package, caught before a board is joined."""
    pj = os.path.join(path, "part.json")
    if not os.path.isfile(pj) or not (part["rows"] or part["default"]):
        return []
    try:
        with open(pj, encoding="utf-8") as f:
            filed = json.load(f)
    except (OSError, ValueError):
        return ["part.json beside pins.md is unreadable"]
    out = []
    sym = [str(p.get("number", "")).strip() for p in (filed.get("symbol") or {}).get("pins", [])]
    sym = sorted({s for s in sym if s}, key=_pin_key)
    listed = sorted({str(p) for row in part["rows"] for p in row["pins"]}, key=_pin_key)
    if sym:
        extra = [p for p in listed if p not in sym]
        if extra:
            out.append("pins.md lists pin %s; the filed symbol has %s"
                       % (", ".join(extra), ", ".join(sym)))
        missing = [p for p in sym if p not in listed]
        if missing and not part["default"]:
            out.append("symbol pin %s has no row and there is no * row" % ", ".join(missing))
    mine, theirs = _pkg_family(part["package"]), _pkg_family(filed.get("package"))
    if mine and theirs and mine != theirs:
        out.append("package: pins.md says %s, the filed part is %s; pin numbering differs "
                   "between packages, re-read this one" % (part["package"], filed.get("package")))
    return out


def row_for(part, pin):
    """The table row governing this pin: explicit if listed, else the '*' row."""
    for row in part["rows"]:
        if pin in row["pins"]:
            return row
    return part["default"]


# ---------------------------------------------------------------- limits

# A symbol is an all-caps name; anything else in a limit cell is prose.
# A bare 'V' is the unit, not a symbol. `%`, `Ω` and `°C` are matched so that
# the number in front of them can be recognised as something other than volts.
# TI writes its supplies '(V+)', '(VCC-)', or bare 'V+-50 mV'; read without
# the sign, the 'V' was dropped as the unit and '(V+)+0.5 V' resolved to 0.5
# (TLV9002IDDFR). The symbol keeps its sign: 'V+', 'VCC-'.
_SUPPLY = r"\(V[A-Z0-9_]*[+-]\)|V[A-Z0-9_]*[+-](?=[+-])"
_TOKEN = re.compile(_SUPPLY + r"|[A-Za-zµμ_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[+-]|%|Ω|°C?")
_GROUND_SYMBOLS = {"GND", "GNDA", "GNDD", "AGND", "DGND", "VSS", "VSSA", "0V"}
# 'VDD-VSS 7.0 V abs max', '(V+)-(V-) 7 V': a rating on the difference between
# two supplies. Summed as written it read 12 V and -7 V; the number is the limit.
_DIFFERENCE = re.compile(r"^\s*(\(V[A-Z0-9_]*[+-]\)|[A-Z][A-Z0-9_]*)\s*-\s*"
                         r"(\(V[A-Z0-9_]*[+-]\)|[A-Z][A-Z0-9_]*)\s+(?=\d)")

# Volts per unit, for the token standing after a number.
_VOLTS = {"V": 1.0, "MV": 1e-3, "KV": 1e3, "UV": 1e-6}
# Units that are not a voltage at all. A limit is in volts, so a number
# wearing one of these is a second fact sharing the cell -- a forward drop's
# test current, a tolerance, a junction temperature -- and adding it to the
# limit is how a catch diode's 60 V reverse rating resolved as 5.7, an LDO's
# 3.3 V output as 5.3, and a TVS's clamp as 28.5 -- three numbers a review
# can read straight off the cache and act on.
_NOT_VOLTS = {"%", "Ω", "OHM", "OHMS", "°", "°C", "C", "K",
              "A", "MA", "UA", "NA", "PA", "W", "MW", "KW", "VA",
              "F", "UF", "NF", "PF", "H", "UH", "NH",
              "S", "MS", "US", "NS", "HZ", "KHZ", "MHZ", "PPM", "DB"}


def _scale(after):
    """Volts per unit for the token standing after a number: 1.0 when it is a
    volt unit or says nothing either way, None when it names another quantity.

    Unknown words count as volts, so only a recognised wrong unit changes what
    a cell resolves to -- the cautious direction for a cache already written.
    """
    if after is None:
        return 1.0
    token = after.replace("µ", "u").replace("μ", "u").upper()
    if token in _VOLTS:
        return _VOLTS[token]
    if token in _NOT_VOLTS:
        return None
    return 1.0


def split_range(cell):
    """'-0.3 to VDD+0.3' -> ('-0.3', 'VDD+0.3');  'VS+0.3' -> (None, 'VS+0.3').

    A single expression is an upper bound -- '14 V abs max', 'VS+0.3'. That is
    what a one-sided limit means on every datasheet this reads.
    """
    cell = _clean(cell)
    # The limit is the first clause. What follows a comma or semicolon is a
    # second fact ('40 V abs max, 200 mA'; '15 V stand-off; clamps to 24.4 V
    # at 16.4 A') and summing its numbers into the limit gave 240 mA and
    # 40.8 V on the flux board.
    cell = re.split(r"[,;]", cell, maxsplit=1)[0]
    m = re.split(r"\bto\b", cell, maxsplit=1, flags=re.I)
    if len(m) == 2:
        return m[0], m[1]
    return None, cell


def _before_at(expr):
    """'VDD-25 mV at VDD 5.5 V' -> 'VDD-25 mV': what follows 'at' is the test
    condition. Summed into the limit it read the MCP6004's swing as 15.5 V on
    a 5 V rail. `stray_units` still sees the whole clause, so a cell
    that carries a condition is named by the checker."""
    return None if expr is None else re.split(r"\bat\b", expr, maxsplit=1, flags=re.I)[0]


def stray_units(cell):
    """The quantities in the clause that becomes the limit which are not
    voltages: '0.70 V max forward at 5 A' -> ['5 A'].

    `evaluate` passes over these rather than summing them, so the number a
    review sees is at least a voltage. Whether it is the RIGHT voltage is a
    question only a person can answer, which is why `parts --check` names the
    cell: the author put a second fact where the limit goes.
    """
    out = []
    for expr in split_range(cell):
        if not expr:
            continue
        tokens = _TOKEN.findall(expr)
        for i, token in enumerate(tokens):
            if not re.match(r"^\d", token) or i + 1 >= len(tokens):
                continue
            nxt = tokens[i + 1]
            after = tokens[i + 2] if i + 2 < len(tokens) else None
            if _scale(nxt) is None:
                out.append("%s %s" % (token, nxt))
            elif re.match(r"^\d", nxt) or (nxt == "-" and after and re.match(r"^\d", after)):
                # Two numbers side by side, or joined by a dash, are a range or
                # a parenthetical the limit column should not be carrying: a
                # limit is one value, or two joined by 'to'. '0.8V internal ref
                # (792-808 mV typ window)' summed to 793.6 V with an en dash and
                # subtracted to 792.0 with a hyphen, and every unit in it is a
                # volt, so the unit rule above cannot see either.
                out.append("the range %s-%s" % (token, nxt if nxt != "-" else after))
    return out


def evaluate(expr, resolve):
    """Evaluate one side of a limit. -> (volts, [unresolved symbols]).

    `resolve(symbol)` returns volts or None. Prose is dropped: only numbers,
    all-caps symbols and +/- survive, so 'swings 0 to VDD' and '14 V abs max'
    both reduce to arithmetic.

    A number is a voltage only if the unit behind it is one: '5 A' and '±2 %'
    are passed over, and '325 mV' is scaled rather than read as 325 volts.
    """
    if expr is None:
        return None, []
    expr = _DIFFERENCE.sub("", expr)
    tokens = [t[1:-1] if t.startswith("(") else t for t in _TOKEN.findall(expr)]
    value, sign, seen, missing = 0.0, 1, False, []
    for i, token in enumerate(tokens):
        if token in "+-":
            sign = -1 if token == "-" else 1
            continue
        if re.match(r"^\d", token):
            scale = _scale(tokens[i + 1] if i + 1 < len(tokens) else None)
            if scale is None:
                sign = 1                              # a current, a tolerance, a temperature
                continue
            value += sign * float(token) * scale
            sign, seen = 1, True
            continue
        upper = token.upper()
        if token != upper or len(token) < 2:
            sign = 1                                  # prose, or the unit 'V': a sign before it
            continue                                  # ('push-pull') does not carry to the next number
        volts = 0.0 if upper in _GROUND_SYMBOLS else resolve(upper)
        if volts is None:
            missing.append(upper)
            return None, missing
        value += sign * volts
        sign, seen = 1, True
    if not seen:
        return None, missing
    return round(value, 4), missing


def resolve_limit(cell, resolve):
    """A limit cell -> ([lo, hi], [unresolved symbols]).

    lo or hi may be None: a datasheet that states one bound gets one bound.
    """
    if cross_reference(cell) is not None:
        return None, []                       # a pointer `load` could not follow
    lo_expr, hi_expr = map(_before_at, split_range(cell))
    lo, missing_lo = evaluate(lo_expr, resolve)
    hi, missing_hi = evaluate(hi_expr, resolve)
    if lo is None and hi is None:
        return None, sorted(set(missing_lo + missing_hi))
    return [lo, hi], sorted(set(missing_lo + missing_hi))
