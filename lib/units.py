# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""One filed part, several placeable units: a dual op amp as two amps,
a dual transistor as two transistors. KiCad's word for these is a unit;
Other EDAs say part. The tool says unit.

The split is a map stored in part.json under "units". Nothing is
inferred at read time, so the same part.json always derives the same
symbols:

    "units": {"source": "easyeda", "list": [
        {"suffix": "A", "owner": 1, "rename": {"1": "OUT", "2": "IN-"}},
        {"suffix": "B", "owner": 2}]}

    "units": {"source": "donor", "donor": "MMBT3906", "list": [
        {"suffix": "A", "pins": {"B": "2", "C": "3", "E": "4"}},
        {"suffix": "B", "pins": {"B": "1", "C": "6", "E": "5"}}]}

Two sources, because parts arrive two ways. A filed symbol often
already draws a dual as two units and marks every pin and polyline
with owner_part_id -- then the split is a filter and no geometry is
invented. When it draws one box instead (DMMT3906W: six pins named
B1 C1 E1 B2 C2 E2), the drawing comes from a donor: a single-device
part already filed, whose pins are renumbered onto this one. Both
forms name pins explicitly. Neither cuts a box in half by guessing
where the middle is.

`propose` reads a part and suggests a map; it writes nothing. `derive`
turns a map plus a suffix into a one-unit part dict that every reader
downstream treats as an ordinary part.
"""
from __future__ import annotations

import copy
import json
import os
import re

# Every symbol list whose items carry owner_part_id.
GEOMETRY = ("rectangles", "lines", "arcs", "circles", "polylines", "text")

SUFFIXES = "ABCDEFGH"


class SplitError(Exception):
    """The map and the part disagree: a pin that is not there, a donor
    that is not filed. Always names both sides."""


def parts_root() -> str:
    """The part folders: parts_cache.root() ($TOOLS_PARTS, else the parts
    repo's parts/, ~/parts/parts), loaded beside this file so
    any importer finds the same place."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("units_parts_cache", os.path.join(os.path.dirname(os.path.abspath(__file__)), "parts_cache.py"))
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)
    return pc.root()


def load_part(ident: str) -> dict:
    """A filed part by MPN or LCSC id, as the raw dict."""
    base = parts_root()
    want = ident.upper()
    for name in sorted(os.listdir(base)):
        pj = os.path.join(base, name, "part.json")
        if not os.path.isfile(pj):
            continue
        with open(pj) as f:
            d = json.load(f)
        keys = {(d.get("mpn") or "").upper(), (d.get("lcsc_id") or "").upper(), name.upper()}
        if want in keys:
            return d
    raise SplitError(f"{ident} is not filed under {base}")


# -- reading a map ----------------------------------------------------

def unit_map(part: dict) -> dict | None:
    """The part's map, or None when it is a single-unit part."""
    m = part.get("units")
    return m if m and m.get("list") else None


def suffixes(part: dict) -> list[str]:
    m = unit_map(part)
    return [u["suffix"] for u in m["list"]] if m else []


def split_ref(ref: str) -> tuple[str, str]:
    """U1A -> ("U1", "A"); U1 -> ("U1", ""). The suffix is one trailing
    letter after at least one digit, so R10 and C4 keep their names."""
    m = re.fullmatch(r"([A-Za-z]+\d+)([A-Za-z])", ref)
    return (m.group(1), m.group(2).upper()) if m else (ref, "")


# -- deriving one unit ------------------------------------------------

def derive(part: dict, suffix: str, donor: dict | None = None) -> dict:
    """The part as it looks with only unit `suffix` drawn: same mpn,
    same footprint, a symbol of one device. `donor` is required when the
    map says source donor and is not loaded here, so a caller with its
    own library keeps control of where parts come from."""
    m = unit_map(part)
    if not m:
        raise SplitError(f"{part.get('mpn')} has no unit map")
    entry = next((u for u in m["list"] if u["suffix"].upper() == suffix.upper()), None)
    if entry is None:
        raise SplitError(f"{part.get('mpn')} has no unit {suffix}; it has "
                         + ", ".join(suffixes(part)))
    source = m.get("source")
    if source == "easyeda":
        sym = _from_owner(part, entry)
    elif source == "donor":
        if donor is None:
            donor = load_part(m["donor"])
        sym = _from_donor(part, entry, donor)
    elif source == "box":
        sym = _from_box(part, entry)
    else:
        raise SplitError(f"{part.get('mpn')}: unit source must be easyeda, donor or box, "
                         f"not {source!r}")
    out = copy.deepcopy(part)
    out["symbol"] = sym
    out["part_count"] = 1
    out.pop("units", None)
    out["unit"] = {"suffix": entry["suffix"].upper(), "of": part.get("mpn") or part.get("lcsc_id"),
                   "pins": [p["number"] for p in sym["pins"]]}
    return out


def _rename(entry: dict, pins: list[dict]) -> list[dict]:
    ren = {str(k): v for k, v in (entry.get("rename") or {}).items()}
    for p in pins:
        if p["number"] in ren:
            p["name"] = ren[p["number"]]
    return pins


def _from_owner(part: dict, entry: dict) -> dict:
    """Keep what the filed symbol already assigned to this unit.
    Coordinates are left alone: every unit is drawn around the same
    origin, so a filter is the whole operation."""
    owner = entry.get("owner")
    if owner is None:
        raise SplitError(f"unit {entry['suffix']}: source easyeda needs an owner")
    src = part["symbol"]
    keep = lambda items: [copy.deepcopy(i) for i in items if i.get("owner_part_id") == owner]
    pins = keep(src["pins"])
    if not pins:
        raise SplitError(f"unit {entry['suffix']}: no pin has owner_part_id {owner}")
    sym = {"pins": _rename(entry, pins)}
    for k in GEOMETRY:
        sym[k] = keep(src.get(k, []))
    for p in sym["pins"]:
        p["owner_part_id"] = 1
    for k in GEOMETRY:
        for g in sym[k]:
            g["owner_part_id"] = 1
    return sym


def _from_donor(part: dict, entry: dict, donor: dict) -> dict:
    """The donor's drawing, its pins renumbered onto this part. The map
    is donor pin name -> this part's pin number; a name the donor does
    not have, or a number this part does not have, is refused.

    A pin keeps the donor's electrical type as well as its place, so a
    donor typed wrong types every unit wrong: MMBT3906 was filed
    with B, C and E all `input`, and KiCad's ERC then wanted a driver on
    the dual's collector. The donor is the symbol, all of it."""
    want = {str(k).upper(): str(v) for k, v in (entry.get("pins") or {}).items()}
    if not want:
        raise SplitError(f"unit {entry['suffix']}: source donor needs a pins map")
    dpins = {(_norm(p["name"])): p for p in donor["symbol"]["pins"]}
    have = {p["number"] for p in part["symbol"]["pins"]}
    sym = copy.deepcopy(donor["symbol"])
    out = []
    for dname, number in want.items():
        key = _norm(dname)
        if key not in dpins:
            raise SplitError(f"unit {entry['suffix']}: donor {donor.get('mpn')} has no pin "
                             f"named {dname}; it has "
                             + ", ".join(sorted(p["name"] for p in donor["symbol"]["pins"])))
        if number not in have:
            raise SplitError(f"unit {entry['suffix']}: {part.get('mpn')} has no pin {number}; "
                             "it has " + ", ".join(sorted(have)))
        p = copy.deepcopy(dpins[key])
        p["number"] = number
        p["owner_part_id"] = 1
        out.append(p)
    sym["pins"] = _rename(entry, out)
    # a donor pin this unit leaves off takes its stub with it: the MCP6001
    # draws VDD and VSS on into the triangle, and units B-D of the MCP6004
    # wore both with nothing on them (svf-bjt-3v3)
    kept = {_norm(n) for n in want}
    gone = [p for p in donor["symbol"]["pins"] if _norm(p["name"]) not in kept]
    sym["polylines"] = [g for g in sym.get("polylines", []) if not _stub_of(g, gone)]
    for k in GEOMETRY:
        for g in sym.get(k, []):
            g["owner_part_id"] = 1
    return sym


def _stub_of(poly: dict, pins: list[dict]) -> bool:
    """A two-point line on a pin's axis that starts at the pin's body end."""
    pts = poly.get("points") or []
    if len(pts) != 2:
        return False
    (x1, y1), (x2, y2) = pts
    for p in pins:
        bx = p["x"] - p["length"] * _DX[p["orientation"]]
        by = p["y"] - p["length"] * _DY[p["orientation"]]
        vertical = _DX[p["orientation"]] == 0
        on_axis = abs(x1 - bx) < 1e-6 and abs(x2 - bx) < 1e-6 if vertical else abs(y1 - by) < 1e-6 and abs(y2 - by) < 1e-6
        if on_axis and any(abs(x - bx) < 1e-6 and abs(y - by) < 1e-6 for x, y in pts):
            return True
    return False


def _from_box(part: dict, entry: dict) -> dict:
    """One filed box, several devices in it: keep this unit's pins and
    shrink the rectangle to fit them. Only for a symbol whose whole
    drawing is one rectangle -- anything else is a picture of a device,
    and cutting it needs a donor, not a crop."""
    src = part["symbol"]
    rects = src.get("rectangles", [])
    drawn = sum(len(src.get(k, [])) for k in GEOMETRY)
    if len(rects) != 1 or drawn != 1:
        raise SplitError(f"unit {entry['suffix']}: source box needs a symbol drawn as one "
                         f"rectangle; {part.get('mpn')} has {drawn} shapes. Use a donor.")
    want = [str(n) for n in (entry.get("numbers") or [])]
    if not want:
        raise SplitError(f"unit {entry['suffix']}: source box needs a numbers list")
    by_num = {p["number"]: p for p in src["pins"]}
    missing = [n for n in want if n not in by_num]
    if missing:
        raise SplitError(f"unit {entry['suffix']}: {part.get('mpn')} has no pin "
                         + ", ".join(missing))
    pins = [copy.deepcopy(by_num[n]) for n in want]
    r = copy.deepcopy(rects[0])
    body = [(p["x"] - p["length"] * _DX[p["orientation"]],
             p["y"] - p["length"] * _DY[p["orientation"]]) for p in pins]
    left, right = min(x for x, _ in body), max(x for x, _ in body)
    top, bottom = min(y for _, y in body), max(y for _, y in body)
    r["x"], r["width"] = left, max(right - left, 1.0)
    r["y"], r["height"] = top, max(bottom - top, 1.0)
    for p in pins:
        p["owner_part_id"] = 1
    r["owner_part_id"] = 1
    sym = {"pins": _rename(entry, pins), "rectangles": [r]}
    for k in GEOMETRY:
        sym.setdefault(k, [])
    return sym


_DX = {"left": -1.0, "right": 1.0, "up": 0.0, "down": 0.0}
_DY = {"left": 0.0, "right": 0.0, "up": -1.0, "down": 1.0}


def _norm(t: str) -> str:
    """Case, spaces and underscores fall away; the sign stays, or an op
    amp's IN+ and IN- are one pin (MCP6001 as donor)."""
    return "".join(ch for ch in str(t).upper() if ch.isalnum() or ch in "+-")


# -- proposing a map --------------------------------------------------

def propose(part: dict, donors: list[dict] | None = None,
            donor: dict | None = None) -> tuple[dict | None, list[str]]:
    """A map for this part, and the reasoning as lines to print. Returns
    (None, why) when the part looks like one device. `donor` settles the
    drawing when several filed parts share the unit's pin names -- an
    NPN and a PNP both being B, C, E. Never writes."""
    why: list[str] = []
    pins = part.get("symbol", {}).get("pins", [])
    mpn = part.get("mpn") or part.get("lcsc_id")
    owners = sorted({p.get("owner_part_id", 1) for p in pins})
    if len(owners) > 1:
        why.append(f"{mpn} is filed as {len(owners)} units "
                   f"(owner_part_id {', '.join(str(o) for o in owners)}); split on that.")
        lst = []
        for suffix, owner in zip(SUFFIXES, owners):
            mine = [p for p in pins if p.get("owner_part_id") == owner]
            ren = _strip_letter({p["number"]: p["name"] for p in mine}, suffix)
            u = {"suffix": suffix, "owner": owner}
            if ren:
                u["rename"] = ren
                why.append(f"  {suffix}: " + ", ".join(f"{n} {mine_name(mine, n)!r} -> {v!r}"
                                                       for n, v in ren.items()))
            lst.append(u)
        return {"source": "easyeda", "list": lst}, why

    ref = (part.get("ref_des") or "").upper()
    if ref not in ("U", "IC", "Q"):
        why.append(f"{mpn}: refdes {ref or '?'}, so not an active device. Only a U, IC "
                   "or Q part has units; a connector's pin groups are its rows.")
        return None, why

    groups, shared = _group_by_name(pins)
    if not groups:
        why.append(f"{mpn}: one unit. Pin names carry no device index, and "
                   "every pin is marked owner_part_id 1.")
        return None, why
    why.append(f"Pin names group into {len(groups)} devices: "
               + "; ".join(f"{k} = " + " ".join(f"{r}{n}" for r, n in sorted(g.items()))
                           for k, g in sorted(groups.items())))
    if shared:
        why.append("Shared, drawn on the first unit: "
                   + " ".join(f"{n} {mine_name(pins, n)}" for n in shared))
    keys = sorted(groups)
    found = [donor] if donor is not None else _pick_donor(groups, donors or [])
    if len(found) > 1:
        why.append("Several filed parts have exactly those pins: "
                   + ", ".join(d.get("mpn") for d in found)
                   + ". A B-C-E drawing is not interchangeable between an NPN and a PNP, "
                     "so name the one you mean with --donor.")
        return None, why
    if found:
        donor = found[0]
        why.append(f"{donor.get('mpn')} has exactly those pins ("
                   + " ".join(sorted(p["name"] for p in donor["symbol"]["pins"]))
                   + "), so its drawing becomes each unit.")
        drawn = {_norm(p["name"]) for p in donor["symbol"]["pins"]}
        supply = {mine_name(pins, n): n for n in shared if _norm(mine_name(pins, n)) in drawn}
        if supply:
            why.append("The donor draws " + " ".join(sorted(supply)) + ", so unit "
                       + SUFFIXES[0] + " carries them.")
        lst = [{"suffix": s, "pins": dict(sorted({**groups[k], **(supply if i == 0 else {})}.items()))}
               for i, (s, k) in enumerate(zip(SUFFIXES, keys))]
        return {"source": "donor", "donor": donor.get("mpn"), "list": lst}, why

    rects = part.get("symbol", {}).get("rectangles", [])
    if len(rects) == 1 and sum(len(part["symbol"].get(k, [])) for k in GEOMETRY) == 1:
        why.append("No filed part has exactly those pin names, and the symbol is one "
                   "plain box, so each unit is that box cropped to its own pins.")
        lst = []
        for i, (s, k) in enumerate(zip(SUFFIXES, keys)):
            nums = [groups[k][r] for r in sorted(groups[k])] + (shared if i == 0 else [])
            lst.append({"suffix": s, "numbers": nums,
                        "rename": _strip_letter({groups[k][r]: mine_name(pins, groups[k][r])
                                                 for r in groups[k]}, s)})
        return {"source": "box", "list": lst}, why

    why.append("No filed part has exactly those pin names, and the symbol is a drawing "
               "rather than a plain box. Name a donor with --donor.")
    return None, why


def mine_name(pins: list[dict], number: str) -> str:
    return next((p["name"] for p in pins if p["number"] == number), "")


def _strip_letter(names: dict, suffix: str) -> dict:
    """"OUT A" on unit A becomes "OUT", so a circuit says U1A.OUT and
    U1B.OUT and the two units are interchangeable by one letter."""
    out = {}
    for number, name in names.items():
        short = re.sub(rf"(?<![A-Za-z0-9]){suffix}(?![A-Za-z0-9])", "", str(name)).strip()
        short = re.sub(r"\s+", " ", short)
        short = re.sub(r"\s+([+\-])", r"\1", short)      # "IN +" is IN+, one pin name
        if short and short != name:
            out[number] = short
    return out


def _group_by_name(pins: list[dict]) -> tuple[dict, list[str]]:
    """Pins named B1 C1 E1 B2 C2 E2, or DISC A .. DISC B, group by their
    device index -- a digit or a letter, leading or trailing. Returns
    (groups, shared): a name carrying no index (GND, VCC) is shared and
    goes to the first unit. Two devices must end up with the same set of
    roles, or there is no grouping and the answer is empty."""
    for alphabet, sep in (("1-8", r"[ _\-]?"), ("A-D", r"[ _\-]")):
        got = _group_on(pins, alphabet, sep)
        if got[0]:
            return got
    return _group_infix(pins)


def _group_infix(pins: list[dict]) -> tuple[dict, list[str]]:
    """The letter inside the name, before the sign: MCP6004's VINA- VINA+
    VOUTA. With no separator VDD reads as role VD on device D, so a role
    only one device has is a shared pin, not a device's."""
    seen = {}
    for p in pins:
        m = re.fullmatch(r"([A-Z]+?)([A-D])([+\-]?)", str(p["name"]).strip().upper())
        if m:
            seen[p["number"]] = (m.group(1) + m.group(3), m.group(2))
    devices: dict[str, set] = {}
    for role, unit in seen.values():
        devices.setdefault(role, set()).add(unit)
    groups: dict[str, dict[str, str]] = {}
    shared: list[str] = []
    for p in pins:
        hit = seen.get(p["number"])
        if not hit or len(devices[hit[0]]) < 2:
            shared.append(p["number"])
            continue
        role, unit = hit
        if role in groups.setdefault(unit, {}):
            return {}, []
        groups[unit][role] = p["number"]
    return _accept(groups, shared, pins)


# A device index has to be most of the story. IN1/IN2/OUT1/OUT2 on an
# H-bridge groups just as neatly as B1/C1/E1 does, and it is one device;
# what separates them is that the H-bridge leaves most of its pins
# ungrouped. Two roles per unit, and 70% of the pins spoken for.
MIN_ROLES = 2
MIN_SHARE = 0.7


def _group_on(pins: list[dict], alphabet: str, sep: str) -> tuple[dict, list[str]]:
    idx = rf"[{alphabet}]"
    groups: dict[str, dict[str, str]] = {}
    shared: list[str] = []
    for p in pins:
        name = str(p["name"]).strip().upper()
        m = (re.fullmatch(rf"([A-Z+\-]+?){sep}({idx})", name)
             or re.fullmatch(rf"({idx}){sep}([A-Z+\-]+)", name))
        if not m:
            shared.append(p["number"])
            continue
        a, b = m.group(1), m.group(2)
        role, unit = (a, b) if re.fullmatch(idx, b) else (b, a)
        if role in groups.setdefault(unit, {}):
            return {}, []
        groups[unit][role] = p["number"]
    return _accept(groups, shared, pins)


def _accept(groups: dict, shared: list[str], pins: list[dict]) -> tuple[dict, list[str]]:
    """Two or more devices with the same roles, and most of the pins theirs."""
    if len(groups) < 2 or len({tuple(sorted(g)) for g in groups.values()}) != 1:
        return {}, []
    if len(next(iter(groups.values()))) < MIN_ROLES:
        return {}, []
    grouped = sum(len(g) for g in groups.values())
    if pins and grouped / len(pins) < MIN_SHARE:
        return {}, []
    return groups, shared


def _pick_donor(groups: dict, donors: list[dict]) -> list[dict]:
    """Every filed part drawn with exactly this unit's pin names. More
    than one is an answer too: the caller has to choose."""
    want = {_norm(r) for r in next(iter(groups.values()))}
    out = []
    for d in donors:
        names = {_norm(p["name"]) for p in d.get("symbol", {}).get("pins", [])}
        if names == want and d.get("part_count", 1) == 1 and not unit_map(d):
            out.append(d)
    return out
