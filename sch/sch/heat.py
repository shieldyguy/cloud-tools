# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch heat DESIGN|BLOCK [--ambient C] [--volts NET=V] [--load NET=AMPS] [--json] — the watts and junction temperature of each part that burns a stated current, from the circuit file

    sch heat ldo-ap2112k-3v3                  the block's stated operating point, at 25 C ambient
    sch heat DESIGN --ambient 50              in a warm box
    sch heat DESIGN --load +3V3=300mA         a draw the files do not state

Before any board: a linear regulator turns every volt between its input
and its output into heat, P = (Vin - Vout) x I, and a small package
cannot shed much of it. `pcb heat` answers the same question on a laid-out
board's copper; this one answers it from the circuit file, while the part
can still change.

What it reads, each number with where it came from (the output says):

  a net's volts   --volts; the bench's `source NET V` (docs/sim.txt); the
                  plan question's "from a 5 V input", on the in flag it
                  fits; a power net's name (+5V, +3V3); a flag caption that
                  opens with its volts ("3.3 V, ..."), or the top of the
                  range it opens with ("2.5 to 6 V; ...")
  a load          --load; the bench's `load NET OHMS` at the net's volts;
                  the plan question's "at 500 mA" on the one out flag; an
                  out flag caption that opens "VOLTS, CURRENT" ("3.3 V, 600 mA
                  max": what the block promises a paster). The first in
                  this order is the one judged: a design that uses a block
                  at 100 mA says so (--load, its bench, its question) and
                  is judged at 100 mA; a caption's max is judged only when
                  nothing else states the draw. The output names the source.

What it computes, for each loaded net with known volts:

  pass element    each part with a pin on the loaded net and a pin on a
                  net of higher stated volts, capacitors aside: (Vhigh -
                  Vnet) x I. A net fed through an inductor, or by a
                  part filed as a switching converter (params kind
                  power_module, switching_regulator, ac_dc: a module
                  with its switches and inductor inside), is a
                  switcher's output; its loss is the converter's
                  efficiency and is not computed here (said).
  resistor        each resistor between two nets of known volts: dV^2 / R,
                  against its filed power rating.

  junction        ambient + W x thetaJA, against the max junction
                  temperature. thetaJA and Tj max come from the filed
                  part's pins.md (the first "θJA ... N °C/W" and "Tj /
                  junction ... N °C" it carries, quoted back); without
                  them it assumes 250 K/W (a SOT-23-class package on its
                  pads) and 125 C, and says so.

A hot part's line names what to turn: the load the package carries at
this Vin, the Vin it carries at this load, the thetaJA it would need, or
a buck block (`sch blocks`). `sch status` carries each hot part as an
open line and makes its turn the next command once the circuit is written.
Exit 1 when a part runs past its limit, 0 otherwise.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

THETA_ASSUMED = 250.0       # K/W: a SOT-23-class package on its own pads, no copper pour
TJ_ASSUMED = 125.0          # C: the commonest max junction temperature of small regulators
AMBIENT = 25.0
# a filed part of one of these kinds switches: its loss is its efficiency, not (Vin - Vout) x I
SWITCHERS = ("power_module", "switching_regulator", "ac_dc")
# a filed part of one of these kinds only senses or taps a higher rail; it does not pass the lower rail's load current
NON_PASS = ("current_monitor", "adc", "comparator", "supervisor", "sensor", "mcu", "interface", "logic", "memory", "rtc", "display", "wireless_module")

_RANGE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:to|-|~)\s*(-?\d+(?:\.\d+)?)\s*V\b")
# a caption that opens with its volts, the shape the cards write ("3.3 V, 600 mA max",
# "2.5 to 6 V; C3 at the pin"); a number later in its prose ("1 V/ms") is not the net's
_LEAD_RANGE = re.compile(r"\s*\+?(-?\d+(?:\.\d+)?)\s*(?:to|-|~)\s*\+?(-?\d+(?:\.\d+)?)\s*V\b(?!\s*/)")
_LEAD_V = re.compile(r"\s*\+?(-?\d+(?:\.\d+)?)\s*V\b(?!\s*/)")
_LEAD_AMPS = re.compile(r"\s*\+?-?\d+(?:\.\d+)?\s*V\s*,\s*(?:up to\s+)?(\d+(?:\.\d+)?)\s*(mA|A)\b")
_THETA = re.compile(r"(?:R\s*)?(?:θ|Θ|th|φ)\s*J\s*-?\s*A\b[^0-9|]{0,40}?(\d+(?:\.\d+)?)\s*°?\s*C\s*/\s*W")
_TJ = re.compile(r"(?:\bT\s*j\b|\bTJ\b|[Jj]unction)(?![-\s]*to)[^|.;]{0,40}?\+?(\d{2,3})\s*°?\s*C\b(?!\s*/\s*W)")


def _amps(m) -> float:
    return float(m.group(1)) / (1000 if m.group(2) == "mA" else 1)


def _snip(text: str, m) -> str:
    return re.sub(r"\s+", " ", text[max(0, m.start() - 10):m.end() + 5]).strip()


def thermal(part_dir: Path | None) -> dict:
    """thetaJA and Tj max off the filed part's pins.md, each with the words
    it was read from, or the assumed number and `assumed`."""
    text = ""
    if part_dir is not None and (part_dir / "pins.md").is_file():
        text = (part_dir / "pins.md").read_text(errors="replace")
    out = {"theta": THETA_ASSUMED, "theta_said": f"assumed {THETA_ASSUMED:g} K/W (no θJA in the filed part's pins.md)",
           "tj_max": TJ_ASSUMED, "tj_said": f"assumed {TJ_ASSUMED:g} C (no max junction temperature in pins.md)"}
    m = _THETA.search(text)
    if m:
        out["theta"], out["theta_said"] = float(m.group(1)), f"pins.md: \"{_snip(text, m)}\""
    m = _TJ.search(text)
    if m:
        out["tj_max"], out["tj_said"] = float(m.group(1)), f"pins.md: \"{_snip(text, m)}\""
    return out


def _bench(path: Path) -> tuple[dict, list]:
    """(net -> volts, [(net, ohms)]) from a bench's dc sources and loads; a ? or
    a waveform source is no stated number."""
    from .values import parse as q
    volts, loads = {}, []
    if not path.is_file():
        return volts, loads
    for raw in path.read_text(errors="replace").splitlines():
        w = raw.split("#", 1)[0].split()
        if len(w) < 3 or "?" in w:
            continue
        if w[0] == "source":
            v = w[3] if w[2].lower() == "dc" and len(w) > 3 else w[2]
            got = q(v)
            if got and got[1] in ("V", ""):
                volts[w[1]] = got[0]
        elif w[0] == "load":
            got = q(w[2])
            if got and got[1] in ("R", ""):
                loads.append((w[1], got[0]))
    return volts, loads


def _parse_pairs(pairs: list[str], unit: str) -> dict:
    from .values import parse as q
    out = {}
    for p in pairs or []:
        net, _, val = p.partition("=")
        got = q(val)
        if not net or not got or got[1] not in (unit, ""):
            raise SystemExit(f"sch heat: {p!r} is not NET=VALUE in {unit} (+3V3=300mA, IN=5V)")
        out[net] = got[0]
    return out


def ask(circuit: Path, ambient: float = AMBIENT, volts_said: list[str] | None = None,
        loads_said: list[str] | None = None) -> dict:
    """The heat question for one circuit file, as one plain object."""
    from . import circuit as cf, library
    from .values import parse as q
    from sim.cli import question_numbers, rail_volts
    st = cf.parse(circuit)
    # a net may stand on several lines (each paste writes its own): its lines are one net
    nets: dict[str, list] = {}
    refs_on: dict[str, set] = {}
    for name, pins in st.nets:
        nets.setdefault(name, []).extend(pins)
        refs_on.setdefault(name, set()).update(p.split(".", 1)[0] for p in pins)
    nets_of: dict[str, set] = {}
    for name, pins in st.nets:
        for p in pins:
            nets_of.setdefault(p.split(".", 1)[0], set()).add(name)
    terms = {n: (d, c) for n, d, c in st.terminals}
    asks = cf.questions(st.plan)
    folders = library.folders()
    info = {}
    for ref, ident, value, *_ in st.parts:
        d = folders.get(ident.upper())
        j = json.loads((d / "part.json").read_text()) if d else {}
        info[ref] = {"ident": ident, "mpn": j.get("mpn") or ident, "dir": d, "value": value or j.get("value") or "",
                     "ref_des": (j.get("ref_des") or re.match(r"[A-Za-z]*", ref).group(0)).upper(),
                     "package": j.get("package") or "", "power": (j.get("ratings") or {}).get("power", ""),
                     "kind": (j.get("params") or {}).get("kind") or ""}

    # the volts on each net, the first statement that gives one
    volts: dict[str, tuple[float, str]] = {}
    for n, v in _parse_pairs(volts_said, "V").items():
        volts[n] = (v, "--volts")
    bench = circuit.parent / "sim.txt"
    b_volts, b_loads = _bench(bench)
    for n, v in b_volts.items():
        volts.setdefault(n, (v, f"the bench: source {n} {v:g}"))
    said_in, said_amps = question_numbers(asks)
    if said_in is not None:
        ins = [n for n, (d, _c) in terms.items() if d == "in"]
        if len(ins) > 1:
            ins = [n for n in ins if (r := _RANGE.search(terms[n][1] or "")) and float(r.group(1)) <= said_in[0] <= float(r.group(2))]
        if len(ins) == 1:
            volts.setdefault(ins[0], (said_in[0], f"the plan's question: \"{said_in[1]}\""))
    for n in nets:
        if n in st.power:
            v = rail_volts(n)
            if v is not None:
                volts.setdefault(n, (v, f"the net's name {n}"))
    for n, (d, cap) in terms.items():
        r = _LEAD_RANGE.match(cap or "")
        one = _LEAD_V.match(cap or "")
        if r:
            volts.setdefault(n, (float(r.group(2)), f"the top of the {n} flag's range \"{cap}\""))
        elif one:
            volts.setdefault(n, (float(one.group(1)), f"the {n} flag's caption \"{cap}\""))

    # the stated draws on each net, in order: --load, the bench, the question,
    # the caption; the first is the one judged
    stated: dict[str, list[tuple[float, str]]] = {}
    for n, a in _parse_pairs(loads_said, "A").items():
        stated.setdefault(n, []).append((a, "--load"))
    for n, ohms in b_loads:
        if n in volts and ohms > 0:
            stated.setdefault(n, []).append((volts[n][0] / ohms, f"the bench: load {n} {ohms:g} at {volts[n][0]:g} V"))
    outs = [n for n, (d, _c) in terms.items() if d == "out"]
    if said_amps is not None and len(outs) == 1:
        stated.setdefault(outs[0], []).append((said_amps[0], f"the plan's question: \"{said_amps[1]}\""))
    for n in outs:
        m = _LEAD_AMPS.match(terms[n][1] or "")
        if m:
            stated.setdefault(n, []).append((_amps(m), f"the {n} flag's caption \"{terms[n][1]}\""))

    parts, notes = [], []
    for n, draws in stated.items():
        amps, said = draws[0]
        if n not in volts:
            notes.append(f"{n}: {amps * 1000:g} mA stated ({said}) and no volts: --volts {n}=V")
            continue
        vn = volts[n][0]
        on = refs_on.get(n, set())
        coils = sorted(r for r in on if info.get(r, {}).get("ref_des") == "L")
        if coils:
            notes.append(f"{n} is fed through {', '.join(coils)}: a switcher's output, whose loss is the converter's "
                         f"efficiency, not computed here")
            continue
        feeders = []
        for r in sorted(on):
            if r not in info or info[r]["ref_des"] in ("C", "R") or info[r]["kind"] in NON_PASS:
                continue
            highs = [(volts[m][0], m) for m in nets_of.get(r, ()) if m != n and m in volts and volts[m][0] > vn]
            if highs:
                feeders.append((r, max(highs)))
        switchers = [r for r, _h in feeders if info[r]["kind"] in SWITCHERS]
        if switchers:
            fed = ", ".join(f"{r} (filed as {info[r]['kind']})" for r in switchers)
            notes.append(f"{n} is fed by {fed}: a switching converter's output, whose loss is the "
                         f"converter's efficiency, not computed here")
            feeders = [f for f in feeders if f[0] not in switchers]
            if not feeders:
                continue
        if not feeders:
            notes.append(f"{n}: {amps * 1000:g} mA stated, and no part joins it to a net of higher stated volts (--volts NET=V states one)")
        for r, (vh, m) in feeders:
            p = (vh - vn) * amps
            th = thermal(info[r]["dir"])
            rise = p * th["theta"]
            tj = ambient + rise
            row = {"ref": r, "part": info[r]["mpn"], "package": info[r]["package"], "kind": "pass",
                   "from": m, "from_volts": vh, "from_said": volts[m][1], "to": n, "to_volts": vn, "to_said": volts[n][1],
                   "amps": amps, "amps_said": said, "watts": round(p, 4), "theta": th["theta"], "theta_said": th["theta_said"],
                   "rise": round(rise, 1), "tj": round(tj, 1), "tj_max": th["tj_max"], "tj_said": th["tj_said"],
                   "hot": tj > th["tj_max"], "shared": len(feeders) > 1}
            budget = (th["tj_max"] - ambient) / th["theta"]          # the watts the package sheds at this ambient
            row["turn"] = {"amps": round(budget / (vh - vn), 4), "vin": round(vn + budget / amps, 2) if amps else None,
                           "theta": round((th["tj_max"] - ambient) / p, 1) if p else None}
            parts.append(row)

    # resistors across two nets of known volts
    for r, d in sorted(info.items()):
        if d["ref_des"] != "R" or len(nets_of.get(r, ())) != 2:
            continue
        a, b = sorted(nets_of[r])
        ohms = q(d["value"])
        if a not in volts or b not in volts or not ohms or ohms[1] not in ("R", "") or ohms[0] <= 0:
            continue
        dv = abs(volts[a][0] - volts[b][0])
        if dv == 0:
            continue
        p = dv * dv / ohms[0]
        rated = q(d["power"]) if d["power"] else None
        parts.append({"ref": r, "part": d["mpn"], "package": d["package"], "kind": "resistor", "from": a, "to": b,
                      "dv": dv, "ohms": ohms[0], "watts": round(p, 4),
                      "rated": rated[0] if rated else None, "rated_said": f"filed rating {d['power']}" if rated else "no power rating filed",
                      "hot": bool(rated) and p > rated[0]})
    return {"circuit": str(circuit), "ambient": ambient, "volts": {n: list(v) for n, v in volts.items()},
            "loads": {n: [list(x) for x in v] for n, v in stated.items()}, "parts": parts, "notes": notes,
            "hot": [p["ref"] for p in parts if p["hot"]]}


def turn(row: dict) -> str:
    """What to turn, for a hot part."""
    if row["kind"] == "resistor":
        return f"a resistor rated above {row['watts']:.2g} W (a bigger package), or a larger value"
    t = row["turn"]
    bits = [f"the load to {t['amps'] * 1000:.0f} mA or less at {row['from_volts']:g} V in"]
    if t["vin"] is not None and t["vin"] > row["to_volts"]:
        bits.append(f"{row['from']} to {t['vin']:g} V or less at this load")
    if t["theta"] is not None:
        bits.append(f"a package of θJA {t['theta']:g} K/W or less")
    bits.append("or a buck block in its place (sch blocks)")
    return "; ".join(bits)


def line(row: dict, ambient: float) -> str:
    if row["kind"] == "resistor":
        return (f"{row['ref']} {row['part']}: {row['watts']:.3g} W ({row['dv']:g} V across {row['ohms']:g} ohm, "
                f"{row['from']} to {row['to']}) against {row['rated_said']}" + ("  HOT" if row["hot"] else ""))
    return (f"{row['ref']} {row['part']}" + (f" ({row['package']})" if row["package"] else "")
            + f": {row['watts']:.3g} W = ({row['from_volts']:g} - {row['to_volts']:g} V) x {row['amps'] * 1000:g} mA, "
            f"{row['from']} to {row['to']}; junction {row['tj']:g} C = {ambient:g} C ambient + {row['rise']:g} C rise "
            f"at {row['theta']:g} K/W, against {row['tj_max']:g} C" + ("  HOT" if row["hot"] else "")
            + (" (several parts join these nets; each is counted carrying it all)" if row["shared"] else ""))


def render(r: dict) -> str:
    out = [f"heat: {Path(r['circuit']).name} at {r['ambient']:g} C ambient (--ambient)"]
    for n, (v, said) in r["volts"].items():
        out.append(f"  volts {n} {v:g} V: {said}")
    for n, draws in r["loads"].items():
        for i, (a, said) in enumerate(draws):
            out.append(f"  load  {n} {a * 1000:g} mA: {said}" + ("  (judged)" if i == 0 else "  (not judged: an earlier source states the draw)"))
    if not r["loads"]:
        out.append("  no load stated: a bench `load NET OHMS`, the plan question's \"at N mA\", an out flag's caption, or --load NET=AMPS")
    for p in r["parts"]:
        out.append("  " + line(p, r["ambient"]))
        if p["kind"] == "pass":
            out.append(f"      θJA {p['theta_said']}; Tj max {p['tj_said']}")
            out.append(f"      volts: {p['from']} {p['from_said']}; {p['to']} {p['to_said']}; current: {p['amps_said']}")
        if p["hot"]:
            out.append(f"      turn: {turn(p)}")
    for n in r["notes"]:
        out.append(f"  note: {n}")
    if r["parts"] and not r["hot"]:
        out.append("  every part within its limit")
    return "\n".join(out)


def findings(circuit: Path, where: str) -> list[tuple[str, str]]:
    """(what, do) for each hot part, for sch status, at the default ambient."""
    r = ask(circuit)
    return [("heat: " + line(p, r["ambient"]), "turn one: " + turn(p) + f"; sch heat {where} shows the sum")
            for p in r["parts"] if p["hot"]]


def main(a) -> int:
    from .project import project
    pj = project(a.design or ".")
    r = ask(pj.circuit, a.ambient, a.volts, a.load)
    print(json.dumps(r, indent=1) if a.json else render(r))
    return 1 if r["hot"] else 0
