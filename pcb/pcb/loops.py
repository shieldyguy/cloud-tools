# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb current BOARD --all: every loop on the board, solved together on the whole board.

The loops come from the board's own netlist and the parts' pins (find(), discover()), and from the
circuit file's intent where it has lines; a line says which cap is meant for which pin, so where one
names a pin, its loop stands in place of the netlist's:
  decoupling   every power pin (pins.md power_in/power_out, else a pin named VDD/VCC/VIN/VBAT/VOUT...,
               else any pin on a rail) with the caps from its net to ground that make the shortest
               pin -> cap -> ground-pad runs, back to the chip's nearest ground pad (a pin typed or
               named ground before a logic pin strapped to ground); none within REACH_MM is said
  hot loop     a buck's input: a chip with a pin on an inductor's net that is no rail (its SW) has its
               input pin's loop as its hot loop (the AP63203's C15 -> U3.3 -> U3.4)
  output loop  a buck's SW pin -> the inductor (a short: the copper's loop) -> the output caps -> the
               chip's ground pad
  gate drive   a chip pin, directly or through one series resistor, on a transistor's gate -> its source
               -> back to the chip (its nearest ground pad, or its pin on the source's net); a gate no
               chip drives (an input FET off a harness wire, its RC filter) is no loop
  bypass CAP REF.PIN, near ... CAP.N CHIP.P   the circuit file's lines, as before
Each port says what it rests on (`basis`: the pins.md, the pinfunction, the name, the line) and the
lines are compared with the netlist pin by pin (`compare`). Every capacitor from a port's rail to
ground is in the network as a short with its ESL, whether a loop names it or not: at 10 MHz they are
all there, and they share the current; the parts a loop runs through (an inductor, a gate, a series
resistor) are shorts with no L of their own, in the network for every port.

One network for the whole board (no crop): the copper rasterised once, the kernels and the
preconditioner built once per frequency, and each port driven in turn with 1 A while the others
stand open. By linearity those N solves are the N x N port impedance matrix Z: its diagonal each
loop's own L with every other loop's copper present, its off-diagonal the coupling M_ij (loop j's
current read as a voltage at loop i's pins, with sign). Superposition then drives the whole design
at once: each port at its own current (the switcher's hot loop at --amps, every other pin at
--pin-amps, a buck's output loop at OUT_RIPPLE x --amps; all assumed) gives the summed current map and the voltage each loop puts on every
other loop's pins. A check drives two ports in one solve against the sum of their single solves.

Out: one table (per loop L_copper and L_loop at 10 MHz, the 50 % hug width, the part that dominates,
the worst neighbour), the worst couplings, a picture of the whole board (the summed current, each
loop drawn and coloured by its copper L against the board's median), and a JSON of it all.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

from . import current as C

ESL_UNKNOWN = 1.0           # nH, a cap whose footprint PARTS_L does not know (said, never silent)


def _is_ground(name: str) -> bool:
    n = (name or "").upper()
    return n == "0" or n.startswith("GND") or n.endswith("GND") or n in ("VSS", "AGND", "DGND", "PGND")


def _two_pad(ps):
    return len({p.num for p in ps}) == 2


REACH_MM = 10.0             # a cap whose pin -> cap -> ground-pad run passes 2 x this is no decoupling of it (said, never silent)
NEAR_MM = 2.0               # caps within this of the nearest one serve the pin with it
OUT_RIPPLE = 0.3            # an output loop's assumed current, as a share of --amps: the inductor's ripple
CHIP = re.compile(r"(U|IC|PS|M|MOD)\d")
SWITCH = re.compile(r"(Q|T)\d")
GROUND_NAME = re.compile(r"^(GND|VSS|AGND|DGND|PGND|SGND|EP|EPAD|PAD|THERMAL|EXP|V(SS|EE))\w*$")
POWER_NAME = re.compile(r"^((A|D|P|IO|S)?V(DD|CC|IN|BAT|BUS|OUT|REF\+|O$|S\+?$|\+)\w*|(AVDD|DVDD|PVDD|IOVDD|PVIN)\w*|OUT)$")
SW_NAME = re.compile(r"^(SW|LX|PH|SW\d|LX\d)$")
POWER_NET = re.compile(r"^([+-]|V(DD|SS|BAT|REF|CC|EE|BUS|IN|SYS)|\d+V\d*$|\d+V\d+)")    # lib/netlist.py's POWER, and VBUS/VIN/VSYS/3V3
ROLE = {"G": "gate", "GATE": "gate", "B": "gate", "BASE": "gate", "S": "source", "SOURCE": "source", "E": "source",
        "EMITTER": "source", "D": "drain", "DRAIN": "drain", "C": "drain", "COLLECTOR": "drain"}


def _pin_name(fn: str) -> str:
    """A pad's pinfunction as a pin name: the STM32WB module's VDDA_16, GND_1_1 read VDDA, GND."""
    return re.sub(r"(_\d+)+$", "", (fn or "").strip()).upper()


def _parts_cache():
    from .kicad import parts_cache
    return parts_cache()


def parts_info(board: Path) -> dict:
    """Each footprint's part and pins, from the board and the parts cache: {ref: {mpn, part, pins: {num:
    {name, type, from}}}}. A pin's name from the part's pins.md, else the pad's pinfunction, else the
    filed part.json's symbol; its type from pins.md only (filed symbols type most pins unspecified)."""
    import os
    doc = C.parse(Path(board).read_text(encoding="utf-8"))
    pc = _parts_cache()
    by_lcsc = None
    out = {}
    for fp in C.find(doc, "footprint"):
        props = {str(p[1]): str(p[2]) for p in C.find(fp, "property") if len(p) > 2}
        ref = props.get("Reference")
        if not ref:
            continue
        pins = {}
        for p in C.find(fp, "pad"):
            f = C.get(p, "pinfunction")
            if f and len(f) > 1 and _pin_name(str(f[1])):
                pins[str(p[1])] = {"name": _pin_name(str(f[1])), "type": None, "from": "the pad's pinfunction"}
        mpn, lcsc = props.get("MPN", "").strip(), props.get("LCSC", "").strip()
        path = None
        if pc is not None:
            if mpn and os.path.isdir(pc.cached(mpn)):
                path = pc.cached(mpn)
            elif lcsc:
                if by_lcsc is None:
                    by_lcsc = {}
                    for _n, d in pc.symbols():
                        try:
                            js = json.loads(Path(d, "part.json").read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            continue
                        if js.get("lcsc_id"):
                            by_lcsc[js["lcsc_id"].upper()] = d
                path = by_lcsc.get(lcsc.upper())
        part = None
        if path:
            part = os.path.basename(path)
            try:
                js = json.loads(Path(path, "part.json").read_text(encoding="utf-8"))
                for q in js.get("symbol", {}).get("pins", []):
                    num, nm = str(q.get("number", "")), _pin_name(str(q.get("name", "")))
                    if num and nm and num not in pins:
                        pins[num] = {"name": nm, "type": None, "from": f"{part}'s part.json symbol"}
            except (OSError, ValueError):
                pass
            if os.path.isfile(os.path.join(path, "pins.md")):
                try:
                    rows = pc.load(path)["rows"]
                except Exception:
                    rows = []
                for row in rows:
                    for n in row["pins"]:
                        pins[str(n)] = {"name": _pin_name(row["name"]) or pins.get(str(n), {}).get("name", ""),
                                        "type": row["type"], "from": f"{part}'s pins.md"}
        out[ref] = {"mpn": mpn, "part": part, "pins": pins}
    return out


def _dist(p, q):
    return math.hypot(p.x - q.x, p.y - q.y)


def _gnd_pad(pads, near, ground, pin=lambda p: {}):
    """A chip's ground pad nearest `near`: a pin its pins.md types ground or named so (VSS, GND, EP) first,
    any pad on ground after (the codec's CSB strapped to GND is no return)."""
    g_ = [p for p in pads if p.net in ground]
    real = [p for p in g_ if pin(p).get("type") == "ground" or GROUND_NAME.match(pin(p).get("name", "") or "")]
    g_ = real or [p for p in g_ if not pin(p).get("name") and not pin(p).get("type")] or g_
    return min(g_, key=lambda p: (_dist(p, near), _natural(p.num))) if g_ else None


def discover(b, info: dict, power: set = frozenset()) -> dict:
    """The loops an engineer would name, from the board's netlist and the parts' pins alone: every power
    pin with its nearest caps and the chip's nearest ground pad, every buck's hot loop and output loop,
    every gate a chip pin drives. {ports, through, said}: each port carries `basis`, what it rests on."""
    by_ref: dict[str, list] = {}
    for p in b.pads:
        by_ref.setdefault(p.ref, []).append(p)
    on_net: dict[str, list] = {}
    for p in b.pads:
        if p.net:
            on_net.setdefault(p.net, []).append(p)
    pin = lambda p: info.get(p.ref, {}).get("pins", {}).get(p.num, {})
    said = []
    # ground: by the net's name, or a net a pins.md calls ground
    ground = {n for n in on_net if _is_ground(n)} | {p.net for p in b.pads if p.net and pin(p).get("type") == "ground"}
    two = {r for r, ps in by_ref.items() if _two_pad(ps)}
    caps = {r for r in two if re.match(r"C\d", r)}
    inductors = {r for r in two if re.match(r"L\d", r)}
    typed = lambda r: any(v.get("type") in ("power_in", "power_out") for v in info.get(r, {}).get("pins", {}).values())
    chips = {r for r, ps in by_ref.items() if (CHIP.match(r) and len({p.num for p in ps}) >= 3) or (typed(r) and not SWITCH.match(r))}
    # switch nodes: a chip pin on an inductor's net that is no rail by name (a buck's SW)
    ind_nets = {p.net for r in inductors for p in by_ref[r] if p.net}
    sw_nets = {}
    for r in chips:
        for p in by_ref[r]:
            nm = pin(p).get("name", "")
            if p.net in ind_nets and p.net not in ground and not (POWER_NET.match(p.net.upper()) or p.net in power):
                sw_nets[p.net] = (p, f"{nm or 'a pin'}, on an inductor's net and no rail")
    # each switcher's far side: the nets its inductors reach beyond the SW node (a buck's output)
    far = {}
    for net, (swp, _w) in sw_nets.items():
        for r in inductors:
            if any(q.net == net for q in by_ref[r]):
                far.setdefault(swp.ref, set()).update(q.net for q in by_ref[r] if q.net != net)
    def cap_gnd(c):
        ps = by_ref[c]
        g_ = [p for p in ps if p.net in ground]
        s_ = [p for p in ps if p.net not in ground]
        return (s_[0], g_[0]) if len(g_) == 1 and len(s_) == 1 else None
    to_gnd = {c: cap_gnd(c) for c in caps}
    to_gnd = {c: v for c, v in to_gnd.items() if v}
    rail_caps: dict[str, list] = {}
    for c, (s_, g_) in to_gnd.items():
        rail_caps.setdefault(s_.net, []).append(c)
    # rails: the circuit file's power line, a power net's name, or a net a pins.md power pin sits on that
    # has a cap to ground (a BST net is typed power_in, its cap runs to SW: no rail)
    rails = {n for n in on_net if n not in ground and n not in sw_nets and
             (n in power or POWER_NET.match(n.upper()) or
              (n in rail_caps and any(pin(p).get("type") in ("power_in", "power_out") and p.ref in chips for p in on_net[n])))}
    def power_pin(p):
        """(is a power pin, the basis)"""
        v = pin(p)
        ty, nm, fr = v.get("type"), v.get("name", ""), v.get("from", "")
        if nm.startswith(("BST", "BOOT", "CB")) and not nm.startswith("BOOT0"):
            return False, ""           # a bootstrap pin: its cap is to the switch node, not to ground
        if ty:
            return ty in ("power_in", "power_out"), f"{nm} {ty} in {fr}"
        if nm:
            if GROUND_NAME.match(nm):
                return False, ""
            return bool(POWER_NAME.match(nm)), f"named {nm} in {fr}"
        return True, f"on rail {p.net}, no pin name or type"
    def gnd_pad(chip, near):
        return _gnd_pad(by_ref[chip], near, ground, pin)
    def nearest_caps(net, near, gnd=None, every=False):
        """The caps from net to ground nearest `near`, by the loop's length: pin to the cap's pad, the cap's
        ground pad back to `gnd`. [(mm, cap)] within REACH_MM, the nearest and those within NEAR_MM of it
        (every one within reach with every=True), and the nearest of all."""
        ln = lambda c: _dist(to_gnd[c][0], near) + (_dist(to_gnd[c][1], gnd) if gnd is not None else 0.0)
        cs = sorted(((ln(c), c) for c in rail_caps.get(net, [])), key=lambda t: (t[0], _natural(t[1])))
        if not cs:
            return [], None
        if cs[0][0] > REACH_MM * (2 if gnd is not None else 1):
            return [], cs[0]
        lim = REACH_MM * (2 if gnd is not None else 1)
        win = cs[0][0] * 1.5 + NEAR_MM if every else cs[0][0] + NEAR_MM
        ranks[(net, near.ref, near.num)] = {c: round(d, 2) for d, c in cs if d <= lim}
        return [(d, c) for d, c in cs if d <= win and d <= lim], cs[0]
    ranks = {}
    capd = lambda c: {"ref": c, "supply": f"{c}.{to_gnd[c][0].num}", "ground": f"{c}.{to_gnd[c][1].num}"}
    ports, through = [], []
    seen_through = set()
    def add_through(ref, a, b_, role):
        if (a, b_) not in seen_through:
            seen_through.add((a, b_))
            pa = next(p for p in by_ref[ref] if f"{ref}.{p.num}" == a)
            through.append({"ref": ref, "supply": a, "ground": b_, "net": pa.net, "w": min(pa.w, pa.h), "esl_nH": 0.0, "role": role})
        return {"ref": ref, "a": a, "b": b_, "role": role}
    switchers = {}
    for net, (swp, why) in sw_nets.items():
        switchers.setdefault(swp.ref, []).append((swp, why))
    no_cap, hot_nets = [], {}
    for chip in sorted(chips, key=_natural):
        for p in sorted(by_ref[chip], key=lambda p: _natural(p.num)):
            if p.net not in rails:
                continue
            ok, why = power_pin(p)
            if not ok:
                continue
            g = gnd_pad(chip, p)
            if g is None:
                said.append(f"{chip}.{p.num} ({why}): {chip} has no pad on ground; no loop")
                continue
            got, best = nearest_caps(p.net, p, g)
            if not got:
                no_cap.append(f"{chip}.{p.num} on {p.net}" + (f" (nearest {best[1]}, a {best[0]:.1f} mm loop)" if best else " (no cap from it to ground)"))
                continue
            kind = "decoupling"
            nm, ty = pin(p).get("name", ""), pin(p).get("type")
            if chip in switchers and p.net not in far.get(chip, set()) and not nm.startswith(("BST", "BOOT")) and \
               (ty == "power_in" or re.match(r"^P?VIN\d*$|^VCC$", nm) or (not ty and not nm)):
                kind = "hot loop"          # a buck's input: the switch current's own cap
                hot_nets.setdefault(chip, set()).add(p.net)
            ports.append({"vdd": f"{chip}.{p.num}", "gnd": f"{chip}.{g.num}", "chip": chip, "net": p.net, "kind": kind,
                          "caps": [capd(c) for _d, c in got], "through": [], "lines": [],
                          "basis": f"netlist: {chip}.{p.num} {why}; " + ", ".join(f"{c} {d:.1f} mm" for d, c in got)
                                   + f" on {p.net}, the shortest pin -> cap -> ground pad runs; ground {chip}.{g.num}, the nearest ground pad",
                          "near_mm": ranks.get((p.net, p.ref, p.num), {})})
    if no_cap:
        said.append(f"power pins with no cap to ground in a {2 * REACH_MM:g} mm loop (pin -> cap -> ground pad; no loop scored): " + "; ".join(no_cap))
    # a buck's output loop: SW -> the inductor -> the output caps -> ground -> the chip's ground pad
    for chip, sws in sorted(switchers.items(), key=lambda kv: _natural(kv[0])):
        for swp, why in sws:
            for L_ in sorted(inductors, key=_natural):
                la = next((q for q in by_ref[L_] if q.net == swp.net), None)
                if la is None:
                    continue
                lb = next(q for q in by_ref[L_] if q is not la)
                if lb.net in hot_nets.get(chip, set()):
                    said.append(f"{chip}: {L_} runs from {chip}'s own input {lb.net} to {swp.net}: a boost, whose hot loop is its output side; not found by the netlist")
                    continue
                g = gnd_pad(chip, swp)
                if g is None:
                    continue
                got, best = nearest_caps(lb.net, lb, g, every=True)
                if not got:
                    said.append(f"{chip}'s output loop: no cap from {lb.net} to ground in a {2 * REACH_MM:g} mm run from {L_}.{lb.num} to {chip}'s ground; no loop")
                    continue
                t = add_through(L_, f"{L_}.{la.num}", f"{L_}.{lb.num}", "inductor")
                ports.append({"vdd": f"{chip}.{swp.num}", "gnd": f"{chip}.{g.num}", "chip": chip, "net": swp.net, "kind": "output loop",
                              "caps": [capd(c) for _d, c in got], "through": [t], "lines": [],
                              "basis": f"netlist: {chip}.{swp.num} on {swp.net} ({why}) -> {L_} -> " + ", ".join(f"{c} {d:.1f} mm" for d, c in got)
                                       + f" on {lb.net} -> ground {chip}.{g.num}; the inductor a short (the copper's loop, not its {L_} henries)"})
    # gate drives: a chip pin, directly or through one series resistor, on a transistor's gate; back by its source
    for q in sorted((r for r, ps in by_ref.items() if SWITCH.match(r) and len({p.num for p in ps}) >= 3), key=_natural):
        roles, fr = {}, ""
        for p in by_ref[q]:
            nm = pin(p).get("name", "")
            if nm in ROLE:
                roles.setdefault(ROLE[nm], p); fr = pin(p).get("from", "")
        if not {"gate", "source"} <= set(roles):
            if len({p.num for p in by_ref[q]}) == 3 and "SOT-23" in b.fpname.get(q, "").upper().replace("SOT23", "SOT-23"):
                pp = {p.num: p for p in by_ref[q]}
                roles, fr = {"gate": pp.get("1"), "source": pp.get("2"), "drain": pp.get("3")}, "the SOT-23 convention (1 G, 2 S, 3 D): no pin names"
                if None in roles.values():
                    continue
            else:
                said.append(f"{q}: no pin names for gate and source; its gate drive not looked for")
                continue
        gp, sp = roles["gate"], roles["source"]
        if gp.net in ground or not gp.net:
            continue
        drivers = []          # (driver pad, [series R through])
        for p in on_net.get(gp.net, []):
            if p.ref in chips and not power_pin(p)[0] and p.net not in rails:
                drivers.append((p, []))
            elif re.match(r"R\d", p.ref) and p.ref in two:
                o = next(x for x in by_ref[p.ref] if x is not p)
                if o.net in ground or o.net in rails or not o.net:
                    continue
                for d_ in on_net.get(o.net, []):
                    if d_.ref in chips and not power_pin(d_)[0]:
                        drivers.append((d_, [(p.ref, f"{p.ref}.{o.num}", f"{p.ref}.{p.num}")]))
        if not drivers:
            continue          # a gate no chip drives (an input FET off a harness wire, its RC filter): no gate drive
        for d_, rs in drivers:
            if sp.net in ground:
                ret, rwhy = gnd_pad(d_.ref, d_), "the driver's nearest ground pad"
            else:
                ret = next((x for x in by_ref[d_.ref] if x.net == sp.net), None)
                rwhy = f"the driver's pin on the source's net {sp.net}"
            if ret is None:
                said.append(f"{q}'s gate drive from {d_.ref}.{d_.num}: the source {q}.{sp.num} is on {sp.net}, no pin of {d_.ref} returns it; no loop")
                continue
            ts = [add_through(r, a_, b_, "series resistor") for r, a_, b_ in rs]
            ts.append(add_through(q, f"{q}.{gp.num}", f"{q}.{sp.num}", "gate to source"))
            ports.append({"vdd": f"{d_.ref}.{d_.num}", "gnd": f"{d_.ref}.{ret.num}", "chip": d_.ref, "net": d_.net, "kind": "gate drive",
                          "caps": [], "through": ts, "lines": [],
                          "basis": f"netlist: {d_.ref}.{d_.num} ({pin(d_).get('name') or 'a chip pin'}) -> " + "".join(f"{r} -> " for r, _a, _b in rs)
                                   + f"{q} gate {q}.{gp.num}, source {q}.{sp.num} (pins by {fr}) -> {ret.ref}.{ret.num}, {rwhy}; "
                                   + "the gate and any series resistor shorts (the copper's loop)"})
    return {"ports": ports, "through": through, "said": said, "rails": sorted(rails), "ground": sorted(ground)}


def _from_lines(board: Path, b, by_ref, pad, chips, said, info=None) -> tuple[dict, set]:
    """The loops the circuit file's bypass and near lines name: {(vdd, gnd): port}, and its power nets."""
    try:
        from .cli import _bypass_rules, _bypass_pins
        rules, fns, said_ = _bypass_rules(board)
    except (ImportError, ModuleNotFoundError) as e:
        said.append(f"the circuit file's lines not read ({e}): the netlist's loops alone")
        return {}, set()
    said += list(said_)
    power = set()
    try:
        from sch.circuit import parse
        from .cli import circuit_file
        circ = circuit_file(board)
        power = set(parse(circ).power) if circ else set()
    except Exception:
        pass
    inductor_nets = {p.net for r, ps in by_ref.items() if re.match(r"L\d", r) for p in ps if p.net}
    pin = lambda p: (info or {}).get(p.ref, {}).get("pins", {}).get(p.num, {})
    def gnd_of(chip, vdd):
        g = _gnd_pad(by_ref[chip], pad[(chip, vdd)], {p.net for p in b.pads if _is_ground(p.net)}, pin)
        return g.num if g else None
    def resolve(ref, pin):
        if (ref, pin) in pad:
            return pin
        norm = lambda t: t.lower().replace(" ", "").replace("_", "")
        hits = sorted({num for (r, num), fn in fns.items() if r == ref and norm(pin) in {norm(f) for f in fn.split("/")}})
        return hits[0] if hits else None
    ports: dict[tuple, dict] = {}
    def add(chip, vdd, cap, kind, line):
        q = pad.get((chip, vdd))
        cps = by_ref.get(cap, [])
        if q is None or not _two_pad(cps):
            said.append(f"{line}: {chip}.{vdd} or {cap} is not on the board as a chip pin and a two-pad part; no loop")
            return
        sup = next((p for p in cps if p.net == q.net), None)
        gp = next((p for p in cps if p is not sup and _is_ground(p.net)), None)
        if sup is None or gp is None:
            said.append(f"{line}: {cap} is not from {chip}.{vdd}'s net ({q.net}) to ground; no loop")
            return
        gnd = gnd_of(chip, vdd)
        if gnd is None:
            said.append(f"{line}: {chip} has no ground pad; no loop")
            return
        if kind == "near" and power and q.net not in power:
            said.append(f"{line}: {cap} on {chip}.{vdd}, but {q.net} is not on the circuit file's power line; no loop")
            return
        # a switcher: a chip pin on an inductor's net other than this rail (its SW node)
        if kind == "near" and any(p.net in inductor_nets and p.net != q.net and not _is_ground(p.net) for p in by_ref[chip]):
            kind = "hot loop"
        key = (f"{chip}.{vdd}", f"{chip}.{gnd}")
        pt = ports.setdefault(key, {"vdd": key[0], "gnd": key[1], "chip": chip, "net": q.net, "caps": [], "through": [], "kind": kind, "lines": []})
        if cap not in [c_["ref"] for c_ in pt["caps"]]:
            pt["caps"].append({"ref": cap, "supply": f"{cap}.{sup.num}", "ground": f"{cap}.{gp.num}"})
        if kind == "hot loop":
            pt["kind"] = kind
        pt["lines"].append(line)
    for r_ in rules:
        verb = getattr(r_, "verb", "")
        if verb == "bypass" and r_.name != "bulk" and len(r_.refs) >= 2:
            cap = r_.refs[0][0]
            line = "bypass " + " ".join(f"{a}.{p}" if p else a for a, p in r_.refs)
            for chip in dict.fromkeys(ref for ref, _p in r_.refs[1:]):
                if chip not in by_ref:
                    continue
                serve = _bypass_pins(chip, rules, fns, {p.num for p in by_ref[chip]})[0].get(cap, set())
                for vdd in sorted(serve, key=lambda v: (len(v), v)):
                    add(chip, vdd, cap, "bypass", line)
        elif verb == "near":
            got = [(ref, resolve(ref, pin)) for ref, pin in r_.refs]
            got = [(ref, n) for ref, n in got if n is not None and (ref, n) in pad]
            line = "near " + " ".join(f"{a}.{n}" for a, n in got)
            for cref, cn in got:
                cp = pad[(cref, cn)]
                if not (re.match(r"C\d", cref) and _two_pad(by_ref[cref])) or _is_ground(cp.net):
                    continue
                for uref, un in got:
                    if uref in chips and pad[(uref, un)].net == cp.net:
                        other = next(p for p in by_ref[cref] if p.num != cn)
                        if _is_ground(other.net):
                            add(uref, un, cref, "near", line)
    for pt in ports.values():
        pt["basis"] = "line: " + "; ".join(dict.fromkeys(pt["lines"]))
    return ports, power


def merge(line_ports: list, found: list) -> tuple[list, list]:
    """The lines' ports first, the netlist's for every pin no line serves. A line says which cap is
    meant for which pin, so it wins; where the netlist would pick another cap, the comparison says so.
    (ports, compare rows {pin, kind, line, line_caps, netlist_caps, agree, kept})."""
    by_vdd = {}
    for pt in line_ports:
        by_vdd.setdefault(pt["vdd"], []).append(pt)
    out, cmp_ = list(line_ports), []
    for pt in found:
        lp = by_vdd.get(pt["vdd"]) if pt["kind"] in ("decoupling", "hot loop") else None
        ncaps = [c_["ref"] for c_ in pt["caps"]]
        if lp:
            lcaps = list(dict.fromkeys(c_["ref"] for q in lp for c_ in q["caps"]))
            if pt["kind"] == "hot loop":
                for q in lp:
                    q["kind"] = "hot loop"
            cmp_.append({"pin": pt["vdd"], "kind": pt["kind"], "line": lp[0]["basis"], "line_caps": lcaps, "netlist_caps": ncaps,
                         "near_mm": pt.get("near_mm", {}), "agree": bool(ncaps) and ncaps[0] in lcaps, "kept": "line"})
            continue
        out.append(pt)
        cmp_.append({"pin": pt["vdd"], "kind": pt["kind"], "line": None, "line_caps": [], "netlist_caps": ncaps or [t["ref"] for t in pt["through"]],
                     "agree": None, "kept": "netlist"})
    for pt in line_ports:
        if not any(c["pin"] == pt["vdd"] for c in cmp_):
            cmp_.append({"pin": pt["vdd"], "kind": pt["kind"], "line": pt["basis"], "line_caps": [c_["ref"] for c_ in pt["caps"]],
                         "netlist_caps": [], "agree": False, "kept": "line"})
    return out, cmp_


def links_for(b, ports, through, ground=frozenset()) -> list:
    """The network's shorts: every cap from a port's rail (or a port cap's net) to ground with its ESL,
    and the parts the ports run through (an inductor, a gate, a series resistor) with none."""
    by_ref: dict[str, list] = {}
    for p in b.pads:
        by_ref.setdefault(p.ref, []).append(p)
    pad = {(p.ref, p.num): p for p in b.pads}
    rails = {pt["net"] for pt in ports if pt["kind"] in ("decoupling", "bypass", "near", "hot loop")} | \
            {pad[tuple(c_["supply"].split(".", 1))].net for pt in ports for c_ in pt["caps"]}
    links = []
    for ref, ps in sorted(by_ref.items(), key=lambda kv: _natural(kv[0])):
        if not (re.match(r"C\d", ref) and _two_pad(ps)):
            continue
        g_ = [p for p in ps if _is_ground(p.net) or p.net in ground]
        s_ = [p for p in ps if p.net in rails]
        if len(g_) == 1 and len(s_) == 1:
            links.append({"ref": ref, "supply": f"{ref}.{s_[0].num}", "ground": f"{ref}.{g_[0].num}", "net": s_[0].net,
                          "w": min(s_[0].w, s_[0].h)})
    used = {(t["a"], t["b"]) for pt in ports for t in pt.get("through", [])}
    return links + [t for t in through if (t["supply"], t["ground"]) in used]


def find(board: Path, lines: bool = True) -> dict:
    """The loops for --all: {ports, links, compare, said}. The netlist's own (every power pin with its
    nearest caps, every buck's hot and output loop, every gate a chip pin drives), and the circuit file's
    bypass and near lines where it has them: a line says which cap serves which pin, so a line's port
    stands in place of the netlist's for its pin. Each port's `basis` says what it rests on."""
    b = C.read(board)
    said = []
    by_ref: dict[str, list] = {}
    for p in b.pads:
        by_ref.setdefault(p.ref, []).append(p)
    pad = {(p.ref, p.num): p for p in b.pads}
    chips = {r for r, ps in by_ref.items() if re.match(r"(U|IC|PS)\d", r) and len({p.num for p in ps}) >= 3}
    try:
        info = parts_info(board)
    except Exception as e:                       # a board the parts cache cannot be read beside: names from nets alone
        info = {}
        said.append(f"the parts' pins not read ({e}): pins by net name alone")
    lp, power = _from_lines(board, b, by_ref, pad, chips, said, info) if lines else ({}, set())
    d = discover(b, info, power)
    said += d["said"]
    ports, compare = merge(list(lp.values()), d["ports"])
    links = links_for(b, ports, d["through"], set(d["ground"]))
    named = {c_["ref"] for pt in ports for c_ in pt["caps"]}
    unnamed = [l_["ref"] for l_ in links if l_["ref"] not in named and re.match(r"C\d", l_["ref"])]
    if unnamed:
        said.append("caps on a loop's rail no loop names as its own (in the network as shorts): " + " ".join(unnamed))
    if not ports:
        said.append("no power pin with a cap to ground, no switcher, no driven gate: no loop to score")
    return {"board": str(board), "ports": ports, "links": links, "compare": compare, "said": said}


def describe(spec: dict) -> list[str]:
    """The ports and what each rests on, and the lines against the netlist: printed before a solve."""
    out = []
    for i, pt in enumerate(spec["ports"]):
        via = " ".join(f"{t['ref']}" for t in pt.get("through", []))
        caps = " ".join(c_["ref"] for c_ in pt["caps"])
        out.append(f"  port {i:<3} {pt['kind']:<11} {pt['vdd']:>7} -> {(via + ' ' + caps).strip():<10} -> {pt['gnd']:<7} {pt['basis']}")
    cmp_ = spec.get("compare", [])
    if any(c["line"] for c in cmp_):
        out.append("  lines against the netlist (each power pin a line names: the cap the line gives, the cap the netlist would pick)")
        for c in cmp_:
            if c["line"]:
                mm = c.get("near_mm", {})
                v = ("same nearest" if c["agree"] else "the netlist found no loop" if not c["netlist_caps"] else
                     "not the nearest: " + ", ".join(f"{k} {mm[k]:.1f}" for k in dict.fromkeys(c["netlist_caps"][:1] + c["line_caps"]) if k in mm)
                     + " mm loops (pin -> cap -> ground pad); the line's kept")
                out.append(f"    {c['pin']:<7} {c['kind']:<11} line {' '.join(c['line_caps']):<8} netlist {' '.join(c['netlist_caps']) or '-':<8} {v}")
        extra = [c["pin"] for c in cmp_ if c["kept"] == "netlist"]
        if extra:
            out.append("    the netlist's own, no line names them: " + " ".join(extra))
    return out


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def _lumps(b, ports, links):
    """Each port's package L and each link's ESL (nH, range, source) from PARTS_L."""
    out_p, out_l = [], {}
    for pt in ports:
        d_ = C.part_L(b, pt["chip"], "package")
        out_p.append({"nH": d_[0], "range": list(d_[1]), "source": d_[2]} if d_ else
                     {"nH": 0.0, "range": None, "source": f"no PARTS_L row for {b.fpname.get(pt['chip'], '?')!r}: counted 0"})
    for l_ in links:
        if "esl_nH" in l_:                 # a part the loop runs through as a short: an inductor, a gate, a series R
            out_l[l_["ref"]] = {"nH": float(l_["esl_nH"]), "range": None, "source": f"{l_.get('role', 'part')}: a short, its own L not counted"}
            continue
        d_ = C.part_L(b, l_["ref"], "esl")
        out_l[l_["ref"]] = ({"nH": d_[0], "range": list(d_[1]), "source": d_[2]} if d_ else
                            {"nH": ESL_UNKNOWN, "range": None, "source": f"no PARTS_L row for {b.fpname.get(l_['ref'], '?')!r}: {ESL_UNKNOWN} nH assumed"})
    return out_p, out_l


def solve(b, ports, links, freqs, grid=0.1, jobs=1, log=print, check_pair=True):
    """The N x N port matrix per frequency. {f: {Z, x, it, t, ...}}, the system, the lumps."""
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    pk, esl = _lumps(b, ports, links)
    sources = [(pt["vdd"], pt["gnd"]) for pt in ports]
    through = [(l_["supply"], l_["ground"]) for l_ in links]
    t0 = time.time()
    S = C.system(b, grid, sources, through, log=log,
                 link_L={(l_["supply"], l_["ground"]): esl[l_["ref"]]["nH"] * 1e-9 for l_ in links},
                 link_w={(l_["supply"], l_["ground"]): l_["w"] for l_ in links})
    t_build = time.time() - t0
    log(f"  network   {S.ne:,} bars, {S.nf:,} nodes, {len(sources)} ports, {len(through)} shorts (caps with their ESL, parts the loops run through); built in {t_build:.1f} s")
    n = len(sources)
    res = {}
    for f in freqs:
        t1 = time.time()
        fs = S.at(f)
        t_fac = time.time() - t1
        done, t_said = [0], [time.time()]
        t2 = time.time()
        def one(j):
            tj = time.time()
            dr = [0.0] * n; dr[j] = 1.0
            s = fs.solve(dr)
            s["t"] = time.time() - tj
            done[0] += 1
            if done[0] == min(jobs, n) or time.time() - t_said[0] > 60:      # the first ports say what the rest will take; then a line a minute
                t_said[0] = time.time()
                el = time.time() - t2
                log(f"  {C._fl(f):>9}  {done[0]} of {n} ports in {el:.0f} s ({s['it']} iterations the last); at this rate the rest take about {el / done[0] * (n - done[0]):.0f} s")
            return s
        if jobs > 1:
            with ThreadPoolExecutor(jobs) as ex:
                sols = list(ex.map(one, range(n)))
        else:
            sols = [one(j) for j in range(n)]
        t_solve = time.time() - t2
        Z = np.array([[sols[j]["Vport"][i] for j in range(n)] for i in range(n)])       # Z[i, j]: V at i for 1 A at j
        row = {"f": f, "Z": Z, "x": [s["x"] for s in sols], "it": [s["it"] for s in sols],
               "resid": [s["resid"] for s in sols], "t_each": [s["t"] for s in sols], "t_factor": t_fac, "t_solve": t_solve, "jobs": jobs}
        if check_pair and n >= 2:
            # superposition: the two most coupled ports driven together in one solve, against the sum
            w = 2 * math.pi * f
            off = np.abs(Z.imag) / w
            np.fill_diagonal(off, -1)
            a_, b_ = np.unravel_index(int(np.argmax(off)), off.shape)
            dr = [0.0] * n; dr[a_] = 1.0; dr[b_] = 1.0
            both = np.array(fs.solve(dr)["Vport"])
            summ = Z[:, a_] + Z[:, b_]
            row["superposition"] = {"ports": [int(a_), int(b_)], "max_rel_err": float(np.max(np.abs(both - summ)) / np.max(np.abs(summ)))}
        res[f] = row
        log(f"  {C._fl(f):>9}  factor {t_fac:.1f} s, {n} ports in {t_solve:.1f} s with {jobs} at a time "
            f"({', '.join(str(k) for k in row['it'])} iterations)")
    return res, S, pk, esl


def drives(ports, amps: float, pin_amps: float) -> list[float]:
    """Each port's assumed current for the whole design driven at once: a switcher's hot loop --amps, its
    output loop OUT_RIPPLE of that (the inductor's ripple), every other loop --pin-amps (a chip pin's
    switching transient, a gate's charge). Assumed, and labelled so."""
    return [amps if pt["kind"] == "hot loop" else OUT_RIPPLE * amps if pt["kind"] == "output loop" else pin_amps for pt in ports]


def lumps(pt) -> list[list[str]]:
    """The parts a port's loop runs through, in order, as pad pairs: each `through` part, then its first cap."""
    out = [[t["a"], t["b"]] for t in pt.get("through", [])]
    if pt["caps"]:
        out.append([pt["caps"][0]["supply"], pt["caps"][0]["ground"]])
    return out


def table(b, ports, links, res, S, pk, esl, f, amps, pin_amps) -> dict:
    """The per-loop rows at f, the worst couplings, the superposed noise."""
    import numpy as np
    row = res[f]
    Z = row["Z"]
    w = 2 * math.pi * f
    n = len(ports)
    Lm = Z.imag / w * 1e9                         # nH: self on the diagonal, M off it
    a = np.array(drives(ports, amps, pin_amps))
    V = Z @ a                                     # every loop's pins with the whole design driven
    net = S.net([], ports[0]["vdd"], ports[0]["gnd"], 1.0)
    capsets = [{c_["ref"] for c_ in pt["caps"]} for pt in ports]
    def same(i, j):
        """Two ports of one cap (C6 on U1.28 and U1.29): one loop seen from two pins, not a coupling."""
        return bool(capsets[i] & capsets[j])
    rows = []
    for i, pt in enumerate(ports):
        cap = pt["caps"][0] if pt["caps"] else None
        lp = lumps(pt)
        I = row["x"][i]
        # the caps' share of the port's L, by energy: sum over every cap of ESL x I_cap^2 for 1 A at the port
        # (non-conjugate, as Z is; the in-phase current): the cap that carries it all gives its whole ESL, two
        # caps in parallel split it. L_copper is the rest: what the layout controls.
        e_own = float(sum(esl[l_["ref"]]["nH"] * (I[S.link_e[(l_["supply"], l_["ground"])]] ** 2).real
                          for l_ in links if (l_["supply"], l_["ground"]) in S.link_e))
        L_loop = Lm[i, i] + pk[i]["nH"]
        L_cu = Lm[i, i] - e_own
        Kx, Ky = S.sheet(I)
        r_ = type("R", (), {"Kx": Kx, "Ky": Ky})()
        hugs, legs = [], []
        seq = [pt["vdd"]] + [q for ab in lp for q in ab] + [pt["gnd"]]
        for a_, b_ in zip(seq[::2], seq[1::2]):
            pth = C.ridge(net, I, a_, b_)
            legs.append([(float(net.xy[q][0]), float(net.xy[q][1]), int(net.nlay[q])) for q in pth])
            hugs.append(C.stretch_hug(net, r_, pth, 0.5)[0])
        share = {l_["ref"]: float(abs(I[S.link_e[(l_["supply"], l_["ground"])]])) for l_ in links if (l_["supply"], l_["ground"]) in S.link_e}
        parts = {"copper": L_cu, "caps' ESL": e_own, f"{pt['chip']} package": pk[i]["nH"]}
        dom = max(parts, key=parts.get)
        others = [(abs(Z[i, j] * a[j]), j) for j in range(n) if j != i and not same(i, j)]
        worst = max(others) if others else (0.0, None)
        rows.append({"loop": rows_name(pt), "kind": pt["kind"], "caps": [c_["ref"] for c_ in pt["caps"]] or [t["ref"] for t in pt.get("through", [])],
                     "vdd": pt["vdd"], "gnd": pt["gnd"], "basis": pt.get("basis", ""),
                     "L_copper_nH": float(L_cu), "L_loop_nH": float(L_loop), "L_self_nH": float(Lm[i, i]), "R_mohm": float(Z[i, i].real * 1e3),
                     "w50_mm": [None if not np.isfinite(h) else float(h) for h in hugs], "dominant": dom,
                     "package": pk[i], "esl": esl[cap["ref"]] if cap else None, "L_caps_esl_nH": e_own, "own_cap_share": share.get(cap["ref"]) if cap else None,
                     "cap_shares": {k: v for k, v in sorted(share.items(), key=lambda kv: -kv[1]) if v > 0.05}, "drive_A": float(a[i]),
                     "noise_mV": float(abs(V[i]) * 1e3), "self_mV": float(abs(Z[i, i] * a[i]) * 1e3),
                     "worst_from": None if worst[1] is None else rows_name(ports[worst[1]], ), "worst_from_mV": float(worst[0] * 1e3),
                     "legs": legs, "cap_link": lp[-1], "lumps": lp})
    med = float(np.median([r["L_copper_nH"] for r in rows])) if rows else 0.0
    for r in rows:
        r["vs_median"] = r["L_copper_nH"] / med if med > 0 else float("nan")
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            if same(i, j):
                continue
            k = Lm[i, j] / math.sqrt(max(Lm[i, i], 1e-9) * max(Lm[j, j], 1e-9))
            # each pair once, in the direction that puts more on the other's pins
            src, dst = (j, i) if abs(Z[i, j] * a[j]) >= abs(Z[j, i] * a[i]) else (i, j)
            pairs.append({"onto": rows[dst]["loop"], "from": rows[src]["loop"], "M_nH": float(Lm[i, j]), "k": float(k),
                          "mV": float(abs(Z[dst, src] * a[src]) * 1e3)})
    pairs.sort(key=lambda p_: -p_["mV"])
    return {"rows": rows, "median_L_copper_nH": med, "pairs": pairs, "drives_A": a.tolist()}


def _pieces(leg, li):
    """A ridge's runs on layer index li (a pad node, layer -1, belongs to every layer), thinned."""
    out, cur = [], []
    for x, y, l in leg:
        if l == li or l < 0:
            cur.append((x, y))
        elif cur:
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return [p[::2] + [p[-1]] if len(p) > 2 else p for p in out if len(p) >= 2]


def rows_name(pt):
    """A loop's name: the part that closes it (its cap, else the last part it runs through) and its pin."""
    end = pt["caps"][0]["ref"] if pt["caps"] else pt["through"][-1]["ref"]
    return f"{end} → {pt['vdd']}"


def picture(b, S, res, tab, f, out: Path, title: str, sub: str) -> Path:
    """The whole board, every copper layer: the summed current of the whole design driven at once
    (log), each loop drawn over it and coloured by its copper L against the board's median."""
    import base64
    import numpy as np
    row = res[f]
    a = np.array(tab["drives_A"])
    I = sum(ai * x for ai, x in zip(a, row["x"]))
    Kx, Ky = S.sheet(I)
    lays = [l for l in C.stack(b) if l in Kx]
    K = {l: np.hypot(np.abs(Kx[l]), np.abs(Ky[l])) for l in lays}
    allk = np.concatenate([K[l][K[l] > 0].ravel() for l in lays]) if lays else np.array([1.0])
    kmax = float(np.percentile(allk, 99.5)) if allk.size else 1.0
    kmin = kmax / 1000
    g = S.g
    xs = [p.x for p in b.pads] + [q[0] for q in b.edge]; ys = [p.y for p in b.pads] + [q[1] for q in b.edge]
    x0, x1, y0, y1 = min(xs) - 2, max(xs) + 2, min(ys) - 2, max(ys) + 2
    Sx = min(16.0, 900.0 / (x1 - x0))
    W, H = (x1 - x0) * Sx, (y1 - y0) * Sx
    pad, top, gap = 30, 96, 30
    rows = tab["rows"]
    tbl_h = 40 + 22 * (len(rows) + 1) + 30 + 20 * min(6, len(tab["pairs"])) + 60
    tw = pad + len(lays) * (W + pad)
    tw = max(tw, 1180)
    th = top + H + gap + tbl_h
    def col(r):
        v = r["vs_median"]
        t = max(0.0, min(1.0, (math.log2(max(v, 1e-6)) + 0.0) / 2.0))     # 1x median green, 4x and past red
        c0, c1, c2 = (40, 170, 80), (240, 170, 30), (220, 30, 30)
        cc = [c0[k] + (c1[k] - c0[k]) * t * 2 for k in range(3)] if t < 0.5 else [c1[k] + (c2[k] - c1[k]) * (t - 0.5) * 2 for k in range(3)]
        return "rgb({:.0f},{:.0f},{:.0f})".format(*cc)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{tw:.0f}" height="{th:.0f}" font-family="Helvetica, Arial, sans-serif">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="{pad}" y="34" font-size="22" font-weight="bold">{title}</text>',
         f'<text x="{pad}" y="58" font-size="14" fill="#555">{sub}</text>',
         f'<text x="{pad}" y="80" font-size="12.5" fill="#333">background: the summed current with every loop driven at once (log, {kmin:.2g} to {kmax:.2g} A/mm); '
         f'each loop: pin → cap on copper, cap → ground pin, coloured by its copper L against the board median (green 1x, amber 2x, red 4x+)</text>']
    for n_, lay in enumerate(lays):
        X0 = pad + n_ * (W + pad); Y0 = top
        M = lambda x, y: (X0 + (x - x0) * Sx, Y0 + (y - y0) * Sx)
        cu = S.L[lay] >= 0
        rgb = np.full((g.ny, g.nx, 3), 245.0)
        rgb[cu] = (205, 205, 205)
        on = K[lay] > kmin
        fr = np.clip(np.log10(np.maximum(K[lay], kmin) / kmin) / 3.0, 0, 1)
        rgb[on] = C.colours(fr[on])
        img = base64.b64encode(C._png(rgb)).decode()
        ix, iy = M(g.x0, g.y0)
        o.append(f'<clipPath id="k{n_}"><rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}"/></clipPath><g clip-path="url(#k{n_})">')
        o.append(f'<rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}" fill="rgb(245,245,245)"/>')
        o.append(f'<image x="{ix:.1f}" y="{iy:.1f}" width="{g.nx * g.d * Sx:.1f}" height="{g.ny * g.d * Sx:.1f}" preserveAspectRatio="none" href="data:image/png;base64,{img}"/>')
        for p in b.pads:
            if lay in p.layers:
                sh = C._pad_outline(p)
                if not isinstance(sh, str):
                    o.append('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in (M(*q) for q in sh)) + '" fill="none" stroke="#333" stroke-width="0.6" stroke-opacity="0.6"/>')
        # the loops, worst on top
        for r in sorted(rows, key=lambda r: r["vs_median"]):
            c_ = col(r)
            wpx = 2.5 + 2.5 * min(1.0, max(0.0, math.log2(max(r["vs_median"], 1e-6)) / 2))
            li = S.lays.index(lay)
            for leg in r["legs"]:
                for piece in _pieces(leg, li):
                    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in (M(*q) for q in piece))
                    o.append(f'<polyline points="{d}" fill="none" stroke="#111" stroke-width="{wpx + 2.4:.1f}" stroke-opacity="0.5" stroke-linejoin="round"/>')
                    o.append(f'<polyline points="{d}" fill="none" stroke="{c_}" stroke-width="{wpx:.1f}" stroke-linejoin="round"/>')
            for ab in r["lumps"] + [[r["vdd"], r["gnd"]]]:          # through the parts and the cap, through the chip: dashed
                (ax, ay), (bx, by) = (M(S.cells[k][0].x, S.cells[k][0].y) for k in ab)
                if lay in S.cells[ab[0]][0].layers:
                    o.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="{c_}" stroke-width="2" stroke-dasharray="4 3"/>')
            if lay not in S.cells[r["vdd"]][0].layers:
                continue
            if r["vs_median"] >= 2:              # a bad one gets a ring at its cap and its pin: seen at a glance
                for k in (r["cap_link"][0], r["vdd"]):
                    cx, cy = M(S.cells[k][0].x, S.cells[k][0].y)
                    o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{2.2 * Sx:.1f}" fill="none" stroke="{c_}" stroke-width="4"/>')
            lx, ly = M(S.cells[r["cap_link"][0]][0].x, S.cells[r["cap_link"][0]][0].y)       # the label at the cap it names
            o.append(f'<text x="{lx + 6:.1f}" y="{ly - 6:.1f}" font-size="{20 if r["vs_median"] >= 2 else 11}" font-weight="bold" fill="{c_}" stroke="white" stroke-width="3" paint-order="stroke">'
                     f'{r["caps"][0]} {r["L_copper_nH"]:.1f}' + (f' nH, x{r["vs_median"]:.1f} median' if r["vs_median"] >= 2 else "") + '</text>')
        o.append("</g>")
        o.append(f'<rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}" fill="none" stroke="#888"/>')
        o.append(f'<text x="{X0 + 6:.1f}" y="{Y0 + 18:.1f}" font-size="13" font-weight="bold" fill="#111" stroke="white" stroke-width="3" paint-order="stroke">{lay}</text>')
        bx0, by0 = X0 + W - 5 * Sx - 12, Y0 + H - 14
        o.append(f'<line x1="{bx0:.1f}" y1="{by0:.1f}" x2="{bx0 + 5 * Sx:.1f}" y2="{by0:.1f}" stroke="#111" stroke-width="5"/>'
                 f'<text x="{bx0 + 2.5 * Sx:.1f}" y="{by0 - 7:.1f}" font-size="11" text-anchor="middle">5 mm</text>')
    # the table
    ty = top + H + gap + 10
    cols_ = [("loop", 0), ("kind", 150), ("L_copper nH", 225), ("L_loop nH", 320), ("× median", 405), ("own cap", 478), ("50 % hug mm", 548), ("dominant", 655),
             ("pins see mV", 790), ("worst neighbour", 885)]
    o.append(f'<text x="{pad}" y="{ty}" font-size="15" font-weight="bold">At {C._fl(f)}, every other loop\'s copper present</text>')
    ty += 26
    for name, x in cols_:
        o.append(f'<text x="{pad + x}" y="{ty}" font-size="12" font-weight="bold" fill="#333">{name}</text>')
    for r in sorted(rows, key=lambda r: -r["vs_median"]):
        ty += 22
        hw = "/".join("—" if h is None else f"{h:.1f}" for h in r["w50_mm"])
        vals = [r["loop"], r["kind"], f'{r["L_copper_nH"]:.2f}', f'{r["L_loop_nH"]:.2f}', f'{r["vs_median"]:.1f}',
                "—" if r["own_cap_share"] is None else f'{100 * r["own_cap_share"]:.0f} %', hw, r["dominant"],
                f'{r["noise_mV"]:.1f}', f'{r["worst_from"] or "—"} {r["worst_from_mV"]:.1f} mV']
        o.append(f'<rect x="{pad - 4}" y="{ty - 15}" width="10" height="18" fill="{col(r)}"/>')
        for (name, x), v in zip(cols_, vals):
            o.append(f'<text x="{pad + x + 10}" y="{ty}" font-size="12.5">{v}</text>')
    ty += 34
    o.append(f'<text x="{pad}" y="{ty}" font-size="14" font-weight="bold">Worst couplings between loops that share no cap (the voltage one loop\'s assumed current puts on the other\'s pins)</text>')
    for p_ in tab["pairs"][:6]:
        ty += 20
        o.append(f'<text x="{pad}" y="{ty}" font-size="12.5">{p_["from"]}  onto  {p_["onto"]}: M {p_["M_nH"]:+.3f} nH, k {p_["k"]:+.3f}, {p_["mV"]:.2f} mV</text>')
    ty += 26
    o.append(f'<text x="{pad}" y="{ty}" font-size="12" fill="#555">L_copper = the port\'s own L less the caps\' ESL by energy (each cap\'s ESL x its share of the current squared); L_loop adds the chip\'s package (PARTS_L). Caps are shorts with their ESL (an L, not the PDN impedance). '
             f'Drives assumed, all in phase: ' + ("; ".join(sorted({f"{r_['kind']} {r_['drive_A']:g} A" for r_ in rows}))) + '.</text>')
    o.append("</svg>")
    out = Path(out)
    out.write_text("\n".join(o))
    png = out.with_suffix(".png")
    try:
        subprocess.run(["rsvg-convert", "-o", str(png), str(out)], check=True)
    except (OSError, subprocess.CalledProcessError):
        return out
    return png


def run(a) -> int:
    """--all with --loops FILE (find()'s JSON): solve, print the table, write the picture and the JSON."""
    t0 = time.time()
    spec = json.loads(Path(a.loops).read_text())
    b = C.read(a.file)
    ports, links = spec["ports"], spec["links"]
    freqs = a.freq or [1e7]
    nl = sum(1 for pt in ports if pt.get("lines"))
    ncap = sum(1 for l_ in links if "esl_nH" not in l_)
    print(f"pcb current --all {Path(a.file).name}: {len(ports)} loops, {nl} from the circuit file's lines and {len(ports) - nl} from the netlist; "
          f"{ncap} caps on their rails, {len(links) - ncap} parts the loops run through as shorts")
    for line in describe(spec):
        print(line)
    for line in spec.get("said", []):
        print(f"  intent    {line}")
    if not ports:
        raise SystemExit("pcb current --all: no loop to score")
    res, S, pk, esl = solve(b, ports, links, freqs, grid=a.grid, jobs=a.jobs, check_pair=True)
    f10 = min(freqs, key=lambda f: abs(math.log10(f / 1e7)))
    tab = table(b, ports, links, res, S, pk, esl, f10, a.amps, a.pin_amps)
    print(f"\n  at {C._fl(f10)}: loop, kind, L_copper, L_loop nH, x median, own cap's share of the current, 50 % hug mm (pin->cap / cap->gnd), dominant, pins see mV, worst neighbour")
    for r in sorted(tab["rows"], key=lambda r: -r["vs_median"]):
        hw = "/".join("-" if h is None else f"{h:.1f}" for h in r["w50_mm"])
        own = "-" if r["own_cap_share"] is None else f"{100 * r['own_cap_share']:.0f}%"
        print(f"  {r['loop']:<16} {r['kind']:<11} {r['L_copper_nH']:6.2f} {r['L_loop_nH']:6.2f}  x{r['vs_median']:4.1f} {own:>5}  {hw:>9}  {r['dominant']:<14} "
              f"{r['noise_mV']:6.1f}  {r['worst_from'] or '-'} {r['worst_from_mV']:.2f} mV")
    print("  worst couplings:")
    for p_ in tab["pairs"][:6]:
        print(f"    {p_['from']} onto {p_['onto']}: M {p_['M_nH']:+.3f} nH, k {p_['k']:+.3f}, {p_['mV']:.2f} mV")
    for f, row in res.items():
        if "superposition" in row:
            sp = row["superposition"]
            print(f"  check     superposition at {C._fl(f)}: ports {sp['ports'][0]} and {sp['ports'][1]} in one solve vs the sum of the two: max error {sp['max_rel_err']:.1e}")
    for f, row in res.items():
        print(f"  time      {C._fl(f)}: factor {row['t_factor']:.1f} s, {len(ports)} ports {row['t_solve']:.1f} s with {row['jobs']} at a time "
              f"(each {min(row['t_each']):.1f}-{max(row['t_each']):.1f} s)")
    out = Path(a.o) if a.o else Path(a.file).with_name(f"loops-{Path(a.file).stem}.svg")
    pic = picture(b, S, res, tab, f10, out, "Every loop on the board", f"{Path(a.file).name}: {len(ports)} loops ({nl} from the circuit file's lines, {len(ports) - nl} from the netlist), one whole-board solve each, {C._fl(f10)}")
    js = {"board": str(a.file), "grid_mm": a.grid, "said": spec.get("said", []), "ports": ports, "links": links, "compare": spec.get("compare", []),
          "rows": [{k: v for k, v in r.items() if k != "legs"} for r in tab["rows"]], "median_L_copper_nH": tab["median_L_copper_nH"],
          "pairs": tab["pairs"], "drives_A": tab["drives_A"],
          "freqs": {str(f): {"L_matrix_nH": (row["Z"].imag / (2 * math.pi * f) * 1e9).tolist(), "R_matrix_mohm": (row["Z"].real * 1e3).tolist(),
                             "iterations": row["it"], "t_factor_s": row["t_factor"], "t_solve_s": row["t_solve"], "jobs": row["jobs"], "t_each_s": row["t_each"],
                             "superposition": row.get("superposition")} for f, row in res.items()}}
    out.with_suffix(".json").write_text(json.dumps(js, indent=1))
    S.close()
    print(f"  {pic}")
    print(f"  {out.with_suffix('.json')}")
    print(f"  {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    # the ports alone, no solve: python -m pcb.loops BOARD [--no-lines] [--json]
    import argparse
    ap = argparse.ArgumentParser(prog="python -m pcb.loops", description="the loops --all would score on BOARD, and what each rests on; no solve")
    ap.add_argument("board")
    ap.add_argument("--no-lines", action="store_true", help="the netlist alone, the circuit file's lines not read")
    ap.add_argument("--json", action="store_true")
    a_ = ap.parse_args()
    sp = find(Path(a_.board), lines=not a_.no_lines)
    if a_.json:
        print(json.dumps(sp, indent=1))
    else:
        print("\n".join(describe(sp)))
        print("  links    " + " ".join(l_["ref"] for l_ in sp["links"]))
        for line in sp["said"]:
            print(f"  intent   {line}")
