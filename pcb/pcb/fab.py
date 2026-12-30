# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""JLC's upload set for one board or a panel: gerbers and drill in a zip
(KiKit's JLC exporter), and the assembly BOM and placement file written
from the board itself. Each footprint carries its LCSC number (pcb seed and
pcb update write it from the circuit file), so no schematic is needed and a
panel from `pcb panel` works the same as a single board.

BOM: Comment, Designator, Footprint, LCSC Part #, one row per LCSC number.
CPL: Designator, Mid X, Mid Y, Layer, Rotation, from kicad-cli's position
export (the footprint origin, which is the body centre on the filed
footprints the PARTS library is built from, so JLC's rotations match). A part
whose origin `parts origin` moved onto its panel feature (a plug face, a
pot shaft: part.json `panel.moved_by`) is written at the body centre the
filed footprint had, the move undone through the part's turn and side,
since JLC places by the centroid its own part data assumes (dock-lite and
skiff reviews: the USB-C 5 mm off the board). The zip loses KiKit's
User.Comments plot, which JLC queries. Pours are filled on a copy before
KiKit plots it (boards are saved unfilled); a pour still empty after the
fill refuses the set.
KiKit's own panel parts (fiducials, tooling, mousebite holes) and the
fiducials `pcb fiducials` lays carry no LCSC number and are left out without
a word; any other part without one is reported.

An LCSC field holding anything but C<digits> is reported and left out of
the BOM: JLC would mismatch it.

--sub REF=LCSC swaps the part number a footprint carries, in the BOM only:
one panel built from one board can carry two sensitivities of the same
SOT-23 (the hall satellite: U1_AJ stays 2N7002, U1_FC becomes
AO3401A). REF is a ref (U1_FC3), a panel tag prefix (U1_FC: every U1 on the
FC boards) or a bare ref (U1: every board's U1). The Comment column takes
the filed part's MPN when the parts repo holds that LCSC id, else the id.
"""
from __future__ import annotations

import csv
import shutil
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from lcsc2kicad import sx


def _fp_at(fp):
    """A footprint's (x, y, rot) in either file form (kicad.fp_xy): 10.0's
    (at ...) or 10.99's (transform ...), and a file in neither said by name.
    Imported late: kicad imports this module."""
    from .kicad import fp_xy
    return fp_xy(fp)


def parts(board: Path) -> list[dict]:
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out = []
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        props = {str(p[1]): str(p[2]) for p in fp if isinstance(p, list) and p and p[0] == "property" and len(p) > 2}
        attr = sx.get(fp, "attr")
        flags = {str(v) for v in (attr[1:] if attr else [])}
        out.append({"ref": props.get("Reference", ""), "value": props.get("Value", ""), "lcsc": props.get("LCSC", "").strip(),
                    "footprint": str(fp[1]).split(":")[-1], "dnp": "dnp" in flags or "exclude_from_bom" in flags,
                    "tht": "through_hole" in flags})
    return out


def parse_subs(spec: str | None) -> dict[str, str]:
    """'U1_FC=AO3401A,R2=0603WAF1002T5E' -> {'U1_FC': 'AO3401A', 'R2': '0603WAF1002T5E'}; a
    pair without '=' or an id that is not C<digits> is a refusal."""
    out = {}
    for item in (spec or "").replace(",", " ").split():
        ref, eq, lcsc = item.partition("=")
        if not eq or not ref or not lcsc.startswith("C") or not lcsc[1:].isdigit():
            raise SystemExit(f"--sub wants REF=C<lcsc id>, got {item!r}")
        out[ref] = lcsc
    return out


def _part_json(lcsc: str) -> dict | None:
    """The part.json filed in the parts repo under this LCSC id, or None."""
    import json
    from .kicad import parts_cache
    pc = parts_cache()
    if pc is None:
        return None
    d = pc.by_lcsc(lcsc)
    if not d:
        return None
    try:
        return json.loads((Path(d) / "part.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mpn_for(lcsc: str) -> str | None:
    """The MPN filed in the parts repo under this LCSC id, or None."""
    j = _part_json(lcsc)
    return (j or {}).get("mpn") or None


def _moved_by(lcsc: str) -> tuple[float, float]:
    """How far `parts origin` moved this part's footprint origin off the body
    centre, in the footprint's own frame (KiCad, Y down); (0, 0) when it did not."""
    j = _part_json(lcsc) if lcsc else None
    mv = ((j or {}).get("panel") or {}).get("moved_by") or [0.0, 0.0]
    return float(mv[0]), float(mv[1])


def body_centre(board: Path) -> dict[str, tuple[float, float, float, str]]:
    """Each footprint's body centre in the board frame as kicad-cli's position
    export gives it (mm, Y negated), with its turn and side: the origin as
    placed, less the panel move turned by the footprint's rotation (and
    mirrored on the back: KiCad's flip negates the footprint's own y, as a
    back part's pads show, so that is the axis mirrored. Mirroring x put a
    back-side USB-C's row 5.7 mm off its board, slider buoys v2, 11/27). A part whose origin never moved comes out at its
    origin, which is how the two are cross-checked."""
    import math
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out = {}
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        props = {str(p[1]): str(p[2]) for p in fp if isinstance(p, list) and p and p[0] == "property" and len(p) > 2}
        ref, lcsc = props.get("Reference", ""), props.get("LCSC", "").strip()
        at = _fp_at(fp)
        x, y, rot = at[0], at[1], (at[2] if len(at) > 2 else 0.0)
        lay = sx.get(fp, "layer")
        back = lay is not None and str(lay[1]) == "B.Cu"
        mx, my = _moved_by(lcsc)
        px, py = -mx, -my                           # the body centre, in the footprint's frame
        if back:
            py = -py
        t = math.radians(rot)
        cx = x + px * math.cos(t) + py * math.sin(t)
        cy = y - px * math.sin(t) + py * math.cos(t)
        out[ref] = (cx, -cy, rot, "Bottom" if back else "Top")
    return out


def _sub_key(ref: str, subs: dict[str, str]) -> str | None:
    """The --sub key that names this ref: the ref itself, a tag prefix the
    panel numbered (U1_FC names U1_FC1..), or the bare ref before the tag."""
    if ref in subs:
        return ref
    for k in subs:
        if ref.startswith(k) and ref[len(k):].isdigit():
            return k
    base = ref.split("_")[0]
    return base if base in subs else None


def apply_subs(ps: list[dict], subs: dict[str, str], mpn_for=_mpn_for) -> list[tuple[str, str, str, str]]:
    """Each part a --sub names takes that LCSC id and, as its BOM comment,
    the filed MPN for it (or the id). Returns [(ref, old id, new id, comment)]."""
    done, names = [], {}
    for p in ps:
        k = _sub_key(p["ref"], subs)
        if k is None:
            continue
        new = subs[k]
        if new not in names:
            names[new] = mpn_for(new) or new
        done.append((p["ref"], p["lcsc"], new, names[new]))
        p["lcsc"], p["value"] = new, names[new]
    return done


def _gerbers_by_cli(board: Path, g: Path) -> subprocess.CompletedProcess:
    """The gerber zip without KiKit (KiCad's Python without it, the cloud
    workspace): kicad-cli plots every copper, mask, paste and silk layer
    and the outline, and writes the drill files, as KiKit's `fab jlcpcb` does
    with the board's own plot settings; the lot zipped into g/gerbers.zip."""
    import re
    import zipfile
    from .kicad import cli, kicad_env
    exe = cli(board)
    if not exe:
        raise SystemExit("pcb fab: kicad-cli not found, and it plots the gerbers: KICAD_CLI, or kicad-cli on PATH "
                         "(the Braid build: bin/setup-kicad, then . DEST/env.sh)")
    exe = str(exe)
    plot = g / "plot"
    shutil.rmtree(g, ignore_errors=True)
    plot.mkdir(parents=True)
    n = sum(1 for _ in re.finditer(r'\(\d+ "In\d+\.Cu"', board.read_text(encoding="utf-8")))
    layers = ["F.Cu"] + [f"In{i}.Cu" for i in range(1, n + 1)] + ["B.Cu", "F.Paste", "B.Paste", "F.Silkscreen",
                                                                   "B.Silkscreen", "F.Mask", "B.Mask", "Edge.Cuts"]
    steps = [[exe, "pcb", "export", "gerbers", str(board), "-o", str(plot), "--layers", ",".join(layers),
              "--no-x2", "--subtract-soldermask"],
             [exe, "pcb", "export", "drill", str(board), "-o", str(plot) + "/", "--format", "excellon",
              "--excellon-separate-th", "--excellon-units", "mm"]]
    out, err = [], []
    for cmd in steps:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=kicad_env())
        out.append(r.stdout)
        err.append(r.stderr)
        if r.returncode != 0:
            return subprocess.CompletedProcess(cmd, r.returncode, "".join(out), "".join(err))
    files = sorted(p for p in plot.iterdir() if p.is_file())
    with zipfile.ZipFile(g / "gerbers.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
    return subprocess.CompletedProcess(steps, 0, f"{len(files)} files plotted by kicad-cli\n", "".join(err))


def write(board: Path, out: Path, dnp: set[str], subs: dict[str, str] | None = None, name: str | None = None,
          sourced: set[str] | None = None) -> dict:
    """The set lands in `out` as NAME_gerbers.zip, NAME_bom.csv and NAME_cpl.csv,
    NAME the design (a file dropped into JLC or Drive says
    whose it is); an earlier set in `out`, bare names or another NAME, is taken away."""
    from .kicad import cli, kicad_env, kicad_python
    out.mkdir(parents=True, exist_ok=True)
    py = kicad_python()        # KiCad 10's Python with KiKit, when here; the Braid build alone plots by its cli
    g = out / "gerbers"
    work = Path(tempfile.mkdtemp(prefix="pcb-fab-"))
    try:
        filled, pours = _filled(board, work)
        from .kicad import for_kicad_python
        has_kikit = py is not None and subprocess.run([str(py), "-c", "import kikit"], capture_output=True, text=True, env=kicad_env()).returncode == 0
        if has_kikit:
            r = subprocess.run([str(py), "-m", "kikit.ui", "fab", "jlcpcb", "--no-assembly", "--no-drc", str(for_kicad_python(filled)), str(g)],
                               capture_output=True, text=True, timeout=900, env=kicad_env())
        else:
            r = _gerbers_by_cli(filled, g)            # cli() picks the build that reads its format
    finally:
        shutil.rmtree(work, ignore_errors=True)
    zips = sorted(g.glob("*.zip"))
    if r.returncode != 0 or not zips:
        raise SystemExit("KiKit's gerber export failed:\n  " + "\n  ".join((r.stderr or r.stdout).strip().splitlines()[-6:]))
    pos = out / "pos.csv"
    exe = cli(board)
    if not exe:
        raise SystemExit("pcb fab: kicad-cli not found, and it exports the placement file: KICAD_CLI, or kicad-cli on PATH "
                         "(the Braid build: bin/setup-kicad, then . DEST/env.sh)")
    r = subprocess.run([str(exe), "pcb", "export", "pos", str(board), "--format", "csv", "--units", "mm", "--side", "both",
                        "-o", str(pos)], capture_output=True, text=True, env=kicad_env())
    if r.returncode != 0 or not pos.exists():
        raise SystemExit("kicad-cli's position export failed: " + (r.stderr or r.stdout).strip()[-300:])
    at = {row["Ref"]: row for row in csv.DictReader(pos.open(encoding="utf-8"))}
    centres = body_centre(board)
    # the frame check: a part whose origin never moved must come out where kicad-cli puts it
    for ref, row in at.items():
        c = centres.get(ref)
        if c and _moved_by(next((p["lcsc"] for p in parts(board) if p["ref"] == ref), "")) == (0.0, 0.0):
            if abs(c[0] - float(row["PosX"])) > 0.01 or abs(c[1] - float(row["PosY"])) > 0.01:
                raise SystemExit(f"fab: body_centre disagrees with kicad-cli's position for {ref} "
                                 f"({c[0]:.3f}, {c[1]:.3f} vs {row['PosX']}, {row['PosY']}); the frame math is wrong, fix fab.py")
    ps = parts(board)
    moved = sorted(p["ref"] for p in ps if _moved_by(p["lcsc"]) != (0.0, 0.0))
    subbed = apply_subs(ps, subs or {})
    unused = sorted(k for k in (subs or {}) if not any(_sub_key(p["ref"], {k: ""}) for p in ps))
    missing, skipped, groups, not_lcsc = [], [], defaultdict(list), []
    placed, sourced_refs = [], []
    for p in ps:
        base = p["ref"].split("_")[0]
        if p["ref"].startswith("KiKit") or not p["ref"] or p["footprint"].startswith("Fiducial"):
            continue
        if p["dnp"] or p["ref"] in dnp or base in dnp:
            skipped.append(p["ref"])
            continue
        if sourced and (p["ref"] in sourced or base in sourced):
            # bought through JLC's global sourcing (DigiKey, Mouser): in the BOM by its part
            # number with the LCSC column empty, matched at JLC to the parts it bought (Sessions)
            groups[("", p["value"], p["footprint"])].append(p["ref"])
            placed.append(p)
            sourced_refs.append(p["ref"])
            continue
        if not p["lcsc"]:
            missing.append(p["ref"])
            continue
        if not (p["lcsc"].startswith("C") and p["lcsc"][1:].isdigit()):
            not_lcsc.append(f"{p['ref']} ({p['lcsc']})")
            continue
        groups[(p["lcsc"], p["value"], p["footprint"])].append(p["ref"])
        placed.append(p)
    name = name or board.stem
    bom = out / f"{name}_bom.csv"
    with bom.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (lcsc, value, footprint), refs in sorted(groups.items(), key=lambda kv: kv[1][0]):
            w.writerow([value, ",".join(sorted(refs)), footprint, lcsc])
    cpl = out / f"{name}_cpl.csv"
    nopos = []
    with cpl.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for p in sorted(placed, key=lambda p: p["ref"]):
            row = at.get(p["ref"])
            if row is None:
                nopos.append(p["ref"])
                continue
            cx, cy = centres.get(p["ref"], (float(row["PosX"]), float(row["PosY"])))[:2]
            w.writerow([p["ref"], f"{cx:.4f}mm", f"{cy:.4f}mm",
                        "Top" if row["Side"].lower().startswith("top") else "Bottom", f"{float(row['Rot']):g}"])
    pos.unlink()
    dropped = _drop_comments(zips[0])
    zp = out / f"{name}_gerbers.zip"
    shutil.move(str(zips[0]), str(zp))
    for old in (out / "bom.csv", out / "cpl.csv", *g.glob("*.zip"), *out.glob("*_bom.csv"), *out.glob("*_cpl.csv"), *out.glob("*_gerbers.zip")):
        if old.exists() and old not in (bom, cpl, zp):
            old.unlink()
    return {"zip": zp, "pours": pours, "bom": bom, "cpl": cpl, "lines": len(groups), "placed": len(placed),
            "bom_lines": sorted((lcsc, sorted(refs)) for (lcsc, _v, _f), refs in groups.items() if lcsc),
            "sourced": sorted(f"{','.join(sorted(refs))} ({value})" for (lcsc, value, _f), refs in groups.items() if not lcsc),
            "tht": sorted(p["ref"] for p in placed if p["tht"]), "skipped": skipped, "missing": missing, "nopos": nopos,
            "subbed": subbed, "unused_subs": unused, "moved": moved, "dropped": dropped,
            "not_lcsc": not_lcsc}


def _stackup(doc) -> dict:
    """Thickness, copper weight, finish and mask colour from the board's
    setup and stackup, JLC's defaults where the file names none."""
    out = {"thickness": None, "oz": None, "finish": None, "mask": None}
    g = sx.get(next((n for n in doc if isinstance(n, list) and n and n[0] == "general"), []) or ["general"], "thickness")
    if g is not None:
        out["thickness"] = float(g[1])
    setup = next((n for n in doc if isinstance(n, list) and n and n[0] == "setup"), None)
    st = sx.get(setup, "stackup") if setup is not None else None
    if st is not None:
        fin = sx.get(st, "copper_finish")
        if fin is not None and str(fin[1]).strip() and str(fin[1]) != "None":
            out["finish"] = str(fin[1])
        for lay in (q for q in st if isinstance(q, list) and q and q[0] == "layer"):
            t, name = sx.get(lay, "type"), str(lay[1])
            if t is not None and str(t[1]) == "copper" and out["oz"] is None and sx.get(lay, "thickness") is not None:
                out["oz"] = round(float(sx.get(lay, "thickness")[1]) / 0.035, 1)
            if name == "F.Mask" and sx.get(lay, "color") is not None:
                out["mask"] = str(sx.get(lay, "color")[1])
    return out


def check(board: Path, panel: bool = False) -> list[str]:
    """What KiCad's DRC finds on a filled copy of the board, as refusal
    lines: the unrouted pads first, then the errors by kind (a panel: the
    unrouted only, its own mousebites and rails being KiKit's). Empty when
    clean. A DRC that cannot run is a finding too: fab needs kicad-cli for
    the CPL anyway (SHT40 breakout: --unreviewed wrote a full order
    set, "next: upload" and all, for a board whose sensor GND pad was open)."""
    from collections import Counter
    from . import kicad
    viol, why = kicad.drc_filled(board)
    if why:
        return [f"DRC did not run ({why})"]
    out = []
    opens = [x for _s, t, x in viol if t == "unconnected_items"]
    if opens:
        out.append(f"{len(opens)} unrouted connection(s): " + "; ".join(o for o in opens[:3]) + ("; ..." if len(opens) > 3 else ""))
    if not panel:
        kinds = Counter(t for s, t, _ in viol if s == "error" and t != "unconnected_items")
        if kinds:
            out.append(f"{sum(kinds.values())} DRC error(s): " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
        # KiCad's DRC passes an open via under a pad's paste; the stencil prints on its barrel (Tally, 12/18)
        ep = kicad.vias_in_paste(board)
        if ep:
            out.append(f"{sum(ep.values())} open via(s) under the paste of " + ", ".join(f"{p} ({k})" for p, k in sorted(ep.items()))
                       + f": pcb thermal BOARD {' '.join(sorted({p.split('.')[0] for p in ep}))} cuts the paste clear of them")
    return out


def order_notes(board: Path, rep: dict, name: str, short: list[str], unsigned: list[str] = (), unclean: list[str] = ()) -> str:
    """The order notes from the board's facts: layers, size, stack-up, finish,
    what is placed on which side, the through-hole parts, what is left off,
    the stock today. Written by hand on every run (svf run 3,
    row 37; run 2 row 56); the quote agent sets JLC's options from them."""
    from .kicad import load
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    b = load(board)
    xs = [x for x, _y, _ in b.outline]; ys = [y for _x, y, _ in b.outline]
    size = f"{max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f} mm (the outline's box)" if xs else "no outline"
    k = _stackup(doc)
    layers = 2 + len(b.inner or ())
    ps = {p["ref"]: p for p in parts(board)}
    cpl = rep.get("cpl")
    sides = set()
    if cpl and Path(cpl).exists():
        sides = {row["Layer"] for row in csv.DictReader(Path(cpl).open(encoding="utf-8"))}
    tht = [f"{r} ({ps[r]['value']}, {ps[r]['footprint']}, {ps[r]['lcsc']})" for r in rep.get("tht", []) if r in ps]
    lines = [f"{name}: order notes, written by pcb fab {time.strftime('%Y-%m-%d %H:%M')} from {board.name}", "",
             f"Board: {layers} layers, {k['oz'] or 1:g} oz copper, FR-4 {k['thickness'] or 1.6:g} mm, {size}. "
             f"{k['mask'] or 'Green'} mask, {k['finish'] or 'HASL'}" + ("" if k["finish"] else " (the board names no finish; JLC's default)") + ".",
             f"Assembly: {' and '.join(sorted(sides)).lower() or 'no'} side{'s' if len(sides) > 1 else ''}, "
             f"{rep.get('placed', 0)} part(s) placed on {rep.get('lines', 0)} BOM line(s).",
             "Through-hole (JLC hand-solders them at its THT rate): " + ("; ".join(tht) if tht else "none") + ".",
             "Left off: " + (" ".join(rep.get("skipped", [])) or "nothing") + ".",
             "Stock at JLC when pcb fab ran: " + ("every line in stock." if not short else "; ".join(short) + "."),
             "Rotations: JLC corrects them at its own review step; take them as they come."]
    if rep.get("dropped"):
        lines.append("The gerber comments layer is left out of the zip on purpose (JLC queries it).")
    if rep.get("sourced"):
        lines.append("Bought through JLC's global sourcing, in the BOM by part number with no LCSC number (order them into "
                     "JLC's parts inventory first, so the BOM matches them): " + "; ".join(rep["sourced"]) + ".")
    if rep.get("missing") or rep.get("not_lcsc"):
        lines.append("Not in the BOM, no LCSC number: " + " ".join(rep.get("missing", []) + rep.get("not_lcsc", [])) + ".")
    for u in unsigned:
        lines.append(f"Made unsigned: {u}.")
    for u in unclean:
        lines.append(f"Made NOT CLEAN (pcb fab --unclean): {u}. Do not order this set as it stands.")
    lines.append("Not ordered, not quoted: an unattended run stops at the fab set (process.md 9).")
    return "\n".join(lines) + "\n"


def _filled(board: Path, work: Path) -> tuple[Path, int]:
    """The board copied into `work` and its pours filled by KiCad (the
    refill pcb drc runs), the board itself untouched: boards are saved
    unfilled, and KiKit plots the fill as saved, so a board straight to
    KiKit ships its planes as bare laminate (control board: zero G36 regions).
    Refused when a pour is still empty after the fill. Returns the copy
    and the number of pours."""
    from .kicad import empty_pours, filled_copy
    copy, why = filled_copy(board, work)
    if copy is None:
        raise SystemExit(f"fab refused: the pours could not be filled ({why})")
    empty = empty_pours(copy)
    if empty:
        raise SystemExit("fab refused: these pours fill to nothing, so their copper would not ship: "
                         + "; ".join(f"{n} on {lay}" for n, lay in empty)
                         + ". pcb drc BOARD says why (a pour with no pad of its net inside, or one its clearance swallows)")
    doc = sx.parse(copy.read_text(encoding="utf-8"))[0]
    return copy, sum(1 for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None)


def stock(bom_lines: list, boards: int = 1) -> list[str]:
    """Stock is a fact of the order day and is asked at the catalogue; this
    export asks none, so a fab run says the stock was not checked."""
    return ["stock not checked: this export asks no catalogue"]


def _drop_comments(zip_path: Path) -> list[str]:
    """KiKit's jlcpcb export plots User.Comments; JLC queries a layer it does
    not make. Taken out of the zip; the names dropped."""
    import shutil
    import tempfile
    import re
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        gone = [n for n in names if "Cmt" in n or "Comment" in n]      # KiKit names it <board>-CmtUser.gbr
        if not gone:
            return []
        tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as o:
            for n in names:
                if n not in gone:
                    o.writestr(n, z.read(n))
    shutil.move(str(tmp), str(zip_path))
    return gone
