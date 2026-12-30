# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The SPICE deck from the circuit and the bench. Two files: NAME.cir
is the circuit under test, its sources, loads and models, a plain
a plain netlist; run.cir is how ngspice runs
it, an .include of the netlist and the control lines that write
out.txt. What is measured is measured on the same file a person opens."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import models as M
from .bench import Bench


def magnitude(v: str) -> float | None:
    """A part's value as a number, by sch's reader: '4.7kΩ' -> 4700,
    '10 uF' -> 1e-5, 'A10K' (a pot's taper letter) -> 1e4; None when
    the text is not a quantity."""
    from sch import values
    w = (v or "").split()
    if len(w) > 1 and re.match(r"^[pnuµμmkKMG]?(F|H|Ω|ohms?|V|A|R)?$", w[1]):
        w[0:2] = [w[0] + w[1]]                         # '10 uF': the unit stands apart
    t = w[0] if w else ""
    q = values.parse(t)
    if q is None and re.match(r"^[A-Za-z]\d", t):
        q = values.parse(t[1:])
    return q[0] if q else None


_SCALES = ((1e9, "G"), (1e6, "meg"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p"), (1e-15, "f"))


def spice(x: float) -> str:
    """4700 -> '4.7k', 1e-6 -> '1u', 0.02 -> '20m': readable in the netlist."""
    if x == 0:
        return "0"
    for scale, suffix in _SCALES:
        if abs(x) >= scale * (1 - 1e-9):
            return f"{x / scale:.6g}{suffix}"
    return f"{x:.6g}"


def node(net: str) -> str:
    """A net's name as a SPICE node. ngspice reads a node called gnd as node 0 whatever the
    deck's ground is, so a net of that name that is not the bench's ground is given another."""
    n = re.sub(r"[^A-Za-z0-9_]", "_", net)
    return "net_" + n if n.lower() == "gnd" else n


def ground_of(circ, bench: Bench) -> str | None:
    return bench.ground or next((n.name for n in circ.nets if n.name.upper() in ("GND", "0V", "VSS")), None)


@dataclass
class Deck:
    netlist: str                                   # NAME.cir
    ground: str
    probes: list[str]                              # bench names in wrdata order: nets, then i:REF
    vectors: dict[str, str]                        # bench name -> ngspice vector
    kinds: dict[str, str] = field(default_factory=dict)          # ref -> kind, for what reached the deck
    models: list[str] = field(default_factory=list)              # filed models used
    guesses: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    includes: dict[str, str] = field(default_factory=dict)       # file name -> text, written beside the netlist
    noise: tuple[str, str, int, str] | None = None               # a noise bench: start, stop, points a decade, the source noise is referred to
    elements: dict[str, str] = field(default_factory=dict)       # element name, lower case -> the part it belongs to
    sealed: dict[str, str] = field(default_factory=dict)         # element name, lower case -> a part simulated by a model file
    unnoised: list[str] = field(default_factory=list)            # generic op amps given no noise figures
    harmonics: int | None = None                                 # how many harmonics thd counts, when the bench says


def kinds_of(circ, bench: Bench) -> dict[str, tuple[str | None, str, M.Filed | None]]:
    """ref -> (kind, how it was decided, the filed model if any). The
    bench's `model REF` line wins; a model filed beside the part is used
    first, then the part's cloud-spice model, then a guess."""
    from sch import library
    folders = library.folders()
    out = {}
    for ref, part in circ.parts.items():
        pins = [(p.number, p.name) for p in part.comp.symbol.pins]
        kind, how = M.kind_of(ref, part.comp, pins)
        if ref in bench.models and bench.models[ref][0] == "lib":
            # a model kept with the design: the same two files a filed part has, in a folder the bench names
            where = ((bench.path.parent if bench.path else Path(".")) / bench.models[ref][1]["dir"]).resolve()
            fm = M.filed(where, f"the bench's model line, {where.name}")
            if fm is None:
                raise SystemExit(f"FAIL bench: model {ref} lib {bench.models[ref][1]['dir']}: no spice/model.lib and spice/pins.md in {where}")
            out[ref] = (kind, "the bench's model line", fm)
            continue
        if ref in bench.models:
            out[ref] = (bench.models[ref][0], "the bench's model line", None)
            continue
        folder = folders.get((part.ident or "").upper()) or folders.get((part.comp.mpn or "").upper())
        # a package drawn as units (U1A, U1B, the supply unit) has its pins across them
        pkg = _package(ref, circ.parts)
        have = {p.number for r2, p2 in circ.parts.items() if r2 == ref or (pkg and _package(r2, circ.parts) == pkg)
                for p in p2.comp.symbol.pins}
        out[ref] = (kind, how, M.filed(folder) or M.cloud(part.comp.mpn or part.ident, sorted(have)))
    return out


def check(circ, bench: Bench, kinds: dict[str, str]) -> list[str]:
    """Every net and ref the bench names, held against the circuit."""
    nets = {n.name for n in circ.nets}
    out: list[str] = []

    def net_ok(what: str, n: str) -> None:
        if n not in nets:
            near = [x for x in nets if x.upper() == n.upper()]
            out.append(f"{what} {n}: no net {n} in the circuit" + (f" (there is {near[0]})" if near else ""))

    if ground_of(circ, bench) is None:
        out.append("no ground: name it in the bench (`ground NET`)")
    elif bench.ground:
        net_ok("ground", bench.ground)
    for s in bench.sources:
        net_ok("source", s.net)
    for n, _ in bench.loads:
        net_ok("load", n)
    for n, _ in bench.starts:
        net_ok("start", n)
    if bench.noise and bench.ac:
        out.append("a bench is one analysis: `noise` or `ac`, not both")
    for file, name, pins in bench.subckts:
        for n in pins:
            if n != "-":
                net_ok(f"subckt {name}", n)
        got = subckt_pins(bench, file, name)
        if isinstance(got, str):
            out.append(f"subckt {name}: {got}")
        elif len(got) != len(pins):
            out.append(f"subckt {name}: it has {len(got)} pins ({' '.join(got)}) and the bench gives {len(pins)} nets")
    for p in bench.probes:
        if p.startswith("i:"):
            ref = p[2:]
            if ref not in circ.parts:
                out.append(f"i({ref}): no part {ref} in the circuit")
            elif kinds.get(ref) != "resistor":
                out.append(f"i({ref}): a current is measured through a resistor of the circuit; {ref} is {kinds.get(ref) or 'not modelled'}")
        else:
            net_ok("probe", p)
    for ref, val in bench.sets.items():
        k = kinds.get(ref)
        if ref not in circ.parts:
            out.append(f"set {ref}: no part {ref} in the circuit")
        elif k == "pot" and not (isinstance(val, float) and 0 <= val <= 1):
            out.append(f"set {ref}: a pot takes a fraction of its track, 0 to 1; got {val}")
        elif k == "switch" and val not in ("open", "closed"):
            out.append(f"set {ref}: a switch is open or closed; got {val}")
        elif k in ("resistor", "capacitor", "inductor") and not (isinstance(val, float) and val > 0):
            out.append(f"set {ref}: a {k} takes a value, as 4.5u; got {val}")
        elif k not in ("pot", "switch", "resistor", "capacitor", "inductor"):
            out.append(f"set {ref}: {ref} is {k or 'not modelled'}; set is for a pot, a switch, or the value of a resistor, capacitor or inductor")
    for ref in bench.models:
        # a package of units is U1 in the bench and U1A..U1D in the circuit
        units = any(p != ref and p.startswith(ref) and p[len(ref):].isalpha() for p in circ.parts)
        if ref not in circ.parts and not units:
            out.append(f"model {ref}: no part {ref} in the circuit")
    return out


def subckt_pins(bench: Bench, file: str, name: str) -> list[str] | str:
    """The pins of .subckt `name` in a bench's library file, in order (its
    `+` continuation lines too); what is wrong, as a sentence, when it is not there."""
    path = (bench.path.parent if bench.path else Path(".")) / file
    if not path.is_file():
        return f"no file {path}"
    text = re.sub(r"\n\+", " ", path.read_text())
    m = re.search(rf"^\s*\.subckt\s+{re.escape(name)}\s+(.*)$", text, re.I | re.M)
    if not m:
        have = re.findall(r"^\s*\.subckt\s+(\S+)", text, re.I | re.M)
        return f"no .subckt {name} in {path.name}" + (f" (it has {', '.join(have)})" if have else "")
    return re.split(r"\bparams:", m.group(1), flags=re.I)[0].split()


def _package(ref: str, parts) -> str | None:
    """U2 for U2A when a sibling U2B.. is in the circuit too, else None."""
    m = re.match(r"^(.*\d)([A-Z])$", ref)
    if not m:
        return None
    base = m.group(1)
    return base if sum(1 for p in parts if re.match(rf"^{re.escape(base)}[A-Z]$", p)) > 1 else None


def build(circ, bench: Bench, title: str, resolved=None) -> Deck:
    """`circ` is sch.circuit's Circuit: parts with comp (part.json), nets
    with (ref, pin number) pins. Refuses a bench that names what the
    circuit does not have (`resolved`, from kinds_of, when the caller
    checked already)."""
    if resolved is None:
        resolved = kinds_of(circ, bench)
        problems = check(circ, bench, {ref: k for ref, (k, _, _) in resolved.items()})
        if problems:
            raise SystemExit("\n".join(f"FAIL bench: {p}" for p in problems))
    net_of: dict[tuple[str, str], str] = {}
    for n in circ.nets:
        for ref, pin in n.pins:
            net_of[(ref, pin)] = n.name
    ground = ground_of(circ, bench)

    def N(ref: str, pin: str) -> str:
        net = net_of.get((ref, pin))
        if net is None:
            return f"nc_{ref}_{pin}"                  # a pin on no net floats
        return "0" if net == ground else node(net)

    lines = [f"* {title}", "* written by sim from the circuit file and its bench",
             "* every model is generic unless the report says it was filed"]
    used, includes, models, guesses, left_out, in_deck = set(), {}, [], [], [], {}
    sealed, unnoised = {}, []
    emitted: set[str] = set()
    for ref, part in sorted(circ.parts.items()):
        pins = [(p.number, p.name) for p in part.comp.symbol.pins]
        mpn = part.comp.mpn or part.ident
        kind, how, fm = resolved[ref]
        params = bench.models[ref][1] if ref in bench.models else {}
        if fm is not None:
            # a package drawn as units (U2A..U2E) is one model: emitted once,
            # each pin found on whichever unit carries it
            pkg = _package(ref, circ.parts)
            if pkg in emitted:
                in_deck[ref] = kind or "filed"; continue
            sibs = [p for p in sorted(circ.parts) if _package(p, circ.parts) == pkg] if pkg else [ref]
            name = pkg or ref
            emitted.add(name)

            def NP(pin: str) -> str:
                on = next((s for s in sibs if (s, pin) in net_of), None)
                return N(on, pin) if on else f"nc_{name}_{pin}"
            includes[fm.file] = fm.text
            for i, unit in enumerate(fm.units):
                suffix = "" if len(fm.units) == 1 else "abcd"[i]
                lines.append(f"{fm.letter}{name}{suffix} {' '.join(NP(pin) for pin in unit)} {fm.name}")
                sealed[f"{fm.letter}{name}{suffix}".lower()] = f"{name} ({mpn}, {fm.source})"
            models.append(f"{name} ({mpn}): {fm.name}, {fm.source}" + (f", {len(fm.units)} units" if len(fm.units) > 1 else ""))
            in_deck[ref] = kind or "filed"; continue
        if kind is None:
            left_out.append(f"{ref} ({mpn}): no model for it, left out of the deck" + (f"; {how}" if how else "")
                            + f"; `parts model {mpn} FILE.lib` files a vendor's"); continue
        if kind in ("resistor", "capacitor", "inductor"):
            val = magnitude(part.value)
            if val is None:
                left_out.append(f"{ref}: value {part.value!r} is not a quantity, left out"); continue
            # the element letter by name: kind[0] made an inductor "I", a
            # current source, and the buck block's output sat at 0 V
            letter = {"resistor": "R", "capacitor": "C", "inductor": "L"}[kind]
            if ref in bench.sets:
                guesses.append(f"{ref}: {spice(bench.sets[ref])} in place of the part's {spice(val)} (set)")
                val = bench.sets[ref]
            lines.append(f"{letter}{ref} {N(ref, pins[0][0])} {N(ref, pins[1][0])} {spice(val)}")
        elif kind == "pot":
            nums = [p[0] for p in pins]
            if not {"1", "2", "3"} <= set(nums):
                left_out.append(f"{ref}: a pot needs pins 1, 2, 3; has {nums}"); continue
            frac = bench.sets.get(ref, 0.5)
            total = magnitude(part.value)
            if total is None:
                left_out.append(f"{ref}: value {part.value!r} is not a quantity, left out"); continue
            for half, a, b, f in (("a", "1", "2", frac), ("b", "2", "3", 1 - frac)):
                if N(ref, a) != N(ref, b):                 # a wiper tied to an end: that half is a wire
                    lines.append(f"R{ref}{half} {N(ref, a)} {N(ref, b)} {{{spice(total)}*{max(f, 1e-4)}}}")
            guesses.append(f"{ref}: pot at {frac:g} of the track from pin 1 ({'set' if ref in bench.sets else 'default'})")
        elif kind == "switch":
            state = bench.sets.get(ref, "open")
            nets = sorted({net_of[(ref, p[0])] for p in pins if (ref, p[0]) in net_of})   # a tactile switch's paired pins share a net
            if len(nets) < 2:
                left_out.append(f"{ref}: a switch between fewer than two nets, left out"); continue
            for i, (a, b) in enumerate(zip(nets, nets[1:])):
                lines.append(f"R{ref}{'abcd'[i]} {'0' if a == ground else node(a)} {'0' if b == ground else node(b)} {'1m' if state == 'closed' else '1G'}")
            guesses.append(f"{ref}: {state} ({'set' if ref in bench.sets else 'default'})")
        elif kind == "connector":
            continue                                   # nothing on the bench end unless a source says so
        elif kind in ("diode", "schottky", "led", "zener"):
            r = M.roles(kind, pins)
            if "a" not in r or "k" not in r:
                left_out.append(f"{ref}: cannot tell anode from cathode by pin name ({pins}); left out"); continue
            if kind == "led":
                colour, said = M.led_colour(part.value, mpn, getattr(part, "label", ""))
                model = f"D_LED_{colour.upper()}"; used.add(f"led:{colour}")
                guesses.append(f"{ref} ({mpn}): {model}, a generic {colour} LED" + ("" if said else "; colour guessed, name it in label="))
            elif kind == "zener":
                volts = M.zener_volts(mpn, getattr(part.comp, "description", "") or "")
                if volts is None:
                    left_out.append(f"{ref} ({mpn}): a zener whose voltage the part number does not say; left out"); continue
                model, _ = M.zener(volts); used.add(f"zener:{volts:g}")
                guesses.append(f"{ref} ({mpn}): {model}, a generic {volts:g} V zener ({how})")
            else:
                model = {"diode": "D_GENERIC", "schottky": "D_SCHOTTKY"}[kind]; used.add(kind)
                guesses.append(f"{ref} ({mpn}): {model}, a generic {kind} ({how})")
            lines.append(f"D{ref} {N(ref, r['a'][0][1])} {N(ref, r['k'][0][1])} {model}")
        elif kind in ("npn", "pnp"):
            r = M.roles(kind, pins)
            if not all(k in r for k in ("c", "b", "e")):
                left_out.append(f"{ref}: cannot tell C, B, E by pin name ({pins}); left out"); continue
            units = sorted({u for role in ("c", "b", "e") for u, _ in r[role]})    # a dual has C1 B1 E1 and C2 B2 E2
            for u in units:
                pick = lambda role: next((n for uu, n in r[role] if uu == u), None)
                c, b, e = pick("c"), pick("b"), pick("e")
                if None in (c, b, e):
                    left_out.append(f"{ref} unit {u}: C, B or E has no pin by name; left out"); continue
                lines.append(f"Q{ref}{u} {N(ref, c)} {N(ref, b)} {N(ref, e)} {'Q_NPN' if kind == 'npn' else 'Q_PNP'}")
            used.add(kind); guesses.append(f"{ref} ({mpn}): generic {kind.upper()} (2N390{'4' if kind == 'npn' else '6'} parameters; {how})" + (f", {len(units)} transistors" if len(units) > 1 else ""))
        elif kind in ("nmos", "pmos"):
            r = M.roles(kind, pins)
            if not all(k in r for k in ("d", "g", "s")):
                left_out.append(f"{ref}: cannot tell D, G, S by pin name ({pins}); left out"); continue
            d, g, s = (N(ref, r[k][0][1]) for k in ("d", "g", "s"))
            lines.append(f"M{ref} {d} {g} {s} {s} {'M_NMOS' if kind == 'nmos' else 'M_PMOS'}")
            used.add(kind); guesses.append(f"{ref} ({mpn}): generic {kind.upper()}, square law, Vth 1.8 V ({how})")
        elif kind == "opamp":
            r = M.roles(kind, pins)
            vp = r.get("vp", [("", None)])[0][1]; vn = r.get("vn", [("", None)])[0][1]
            vref_ref = ref                                        # whose pins the supplies are
            if vp is None or vn is None:
                # a split unit (U1B) carries no supply pins; its sibling (U1A) does
                base = re.sub(r"[A-Z]$", "", ref)
                for ref2, part2 in circ.parts.items():
                    if ref2 == ref or re.sub(r"[A-Z]$", "", ref2) != base:
                        continue
                    r2 = M.roles(kind, [(p.number, p.name) for p in part2.comp.symbol.pins])
                    vp2 = r2.get("vp", [("", None)])[0][1]; vn2 = r2.get("vn", [("", None)])[0][1]
                    if vp2 is not None and vn2 is not None:
                        vp, vn, vref_ref = vp2, vn2, ref2; break
            units = sorted({u for role in ("inp", "inn", "out") for u, _ in r.get(role, [])})
            if not units and "vp" in r and "vn" in r:
                continue                                          # the supply unit of a split symbol
            if vp is None or vn is None or not units:
                left_out.append(f"{ref}: op amp pins not recognised by name ({pins}); left out"); continue
            # a rail-to-rail output keeps tens of millivolts back, not the 1.5 V the
            # subckt assumes; the bench's model line still beats it. The X line
            # carries only what is not the subckt's default; the report says it all
            given = {k: v for k, v in params.items() if k in ("gbw", "a0", "sat", "slew", "en", "in", "fc")}
            noisy = "en" in given or "in" in given
            rr = {"sat": "0.03"} if M.rail_to_rail(mpn) and "sat" not in given else {}
            if M.gbw_of(mpn) and "gbw" not in given:
                rr["gbw"] = M.gbw_of(mpn)
            ps = " ".join(f"{k}={v}" for k, v in {**rr, **given}.items())
            eff = {"gbw": "3meg", "a0": "1e5", "sat": "1.5", "slew": "1meg", **rr, **given}
            for u in units:
                pick = lambda role: next((n for uu, n in r.get(role, []) if uu == u), None)
                inp, inn, out = pick("inp"), pick("inn"), pick("out")
                if None in (inp, inn, out):
                    left_out.append(f"{ref} unit {u}: an input or the output has no pin by name; left out"); continue
                lines.append(f"X{ref}{u} {N(ref, inp)} {N(ref, inn)} {N(ref, out)} {N(vref_ref, vp)} {N(vref_ref, vn)} {'OPAMPN' if noisy else 'OPAMP'} {ps}".rstrip())
            if noisy:
                used.add("opampn")
            else:
                unnoised.append(f"{ref} ({mpn}), a generic op amp given no en= or in= (`model {ref} opamp en=... in=...`),")
            used.add("opamp"); guesses.append(f"{ref} ({mpn}): OPAMP, a generic behavioural op amp (" + " ".join(f"{k}={v}" for k, v in eff.items())
                                              + ("; " + " and ".join(w for k, w in (("sat", "rail-to-rail"), ("gbw", "gbw")) if k in rr) + " by the part number" if rr else "")
                                              + "); slew in V/s, no phase inversion")
        else:
            left_out.append(f"{ref} ({mpn}): {kind} has no generic model; left out"); continue
        in_deck[ref] = kind
    for s in bench.sources:
        n = "0" if s.net == ground else node(s.net)
        if s.via:
            lines.append(f"R_{node(s.net)}_via src_{node(s.net)} {n} {s.via}")
            n = f"src_{node(s.net)}"
        if s.kind == "ac" or ((bench.ac or bench.noise) and s.kind == "sin"):
            # the swept input; a tran bench's sin source drives the sweep by its offset and amplitude
            off, amp = ("0", s.args[0]) if s.kind == "ac" else (s.args[0], s.args[1])
            if bench.noise:
                amp = "1"                              # noise is referred to the input through the gain from 1 V
            lines.append(f"V_{node(s.net)} {n} 0 DC {off} AC {amp}")
        else:
            lines.append(f"V_{node(s.net)} {n} 0 " + (f"DC {s.args[0]}" if s.kind == "dc" else f"{s.kind.upper()}({' '.join(s.args)})"))
    for net, ohms in bench.loads:
        lines.append(f"R_{node(net)}_load {'0' if net == ground else node(net)} 0 {ohms}")
    blocks = {}
    for file, name, pins in bench.subckts:
        # a network from a file between nets of the circuit; an open pin is a node of its own, held by 1 G
        inst = f"X_{name}" + ("" if f"x_{name}".lower() not in blocks else f"_{len(blocks)}")
        nodes = []
        for i, n in enumerate(pins):
            if n == "-":
                nodes.append(f"nc_{name}_{i + 1}")
                lines.append(f"R_nc_{name}_{i + 1} nc_{name}_{i + 1} 0 1G")
            else:
                nodes.append("0" if n == ground else node(n))
        lines.append(f"{inst} {' '.join(nodes)} {name}")
        path = (bench.path.parent if bench.path else Path(".")) / file
        includes[path.name] = path.read_text()
        blocks[inst.lower()] = name
        models.append(f"{name}: a network from the bench's {path.name}, {len(pins)} pins")
    starts = [f"v({node(n)})={v}" for n, v in bench.starts if n != ground]
    if starts:
        lines.append(".nodeset " + " ".join(starts))
    if bench.temp is not None:
        lines.append(f".options temp={bench.temp:g}")
    if bench.options:
        lines.append(".options " + " ".join(bench.options))
    lines.append("")
    for name in sorted(includes):
        lines.append(f'.include "{name}"')
    for k in sorted(used):
        if k.startswith("led:"):
            lines.append(M.LED[k[4:]])
        elif k.startswith("zener:"):
            lines.append(M.zener(float(k[6:]))[1])
        elif k in M.DIODE:
            lines.append(M.DIODE[k])
        else:
            lines.append({"npn": M.NPN, "pnp": M.PNP, "nmos": M.NMOS, "pmos": M.PMOS, "opamp": M.OPAMP,
                          "opampn": M.NOISE + "\n" + M.OPAMPN}[k])
    # which part each element is, for a noise bench's "from" lines: R<ref>, X<ref><unit>, a pot's halves
    elements = {}
    for l in lines:
        tok = l.split()[0] if l.strip() else ""
        if not tok or tok[0] in ".*" or tok.startswith("V_"):
            continue
        owner = next((r for r in sorted(circ.parts, key=len, reverse=True) if tok[1:].lower().startswith(r.lower())), None)
        elements[tok.lower()] = blocks.get(tok.lower()) or owner or tok
    ref_src = None
    if bench.noise:
        # ngspice refers the noise to a source; with none swept, one on a node of its own
        ac_src = next((s for s in bench.sources if s.kind == "ac" or s.kind == "sin"), None)
        ref_src = f"V_{node(ac_src.net)}" if ac_src else "V_noise_ref"
        if not ac_src:
            lines.append("V_noise_ref noise_ref 0 DC 0 AC 1")
    probes = [p for p in bench.probes if p != ground and not p.startswith("i:")] + [p for p in bench.probes if p.startswith("i:")]
    if bench.noise:
        start, stop_f, pts = bench.noise
        first = next((p for p in probes if not p.startswith("i:")), None)
        lines += ["", f".noise v({node(first).lower()}) {ref_src} dec {pts} {start} {stop_f}" if first else "* no net probed", ".end"]
        vectors = {p: f"v({node(p).lower()})" for p in probes}
        return Deck("\n".join(lines) + "\n", ground, probes, vectors, in_deck, models, guesses, left_out, includes,
                    (start, stop_f, pts, ref_src), elements, sealed, unnoised)
    if bench.ac:
        # a sweep about the operating point, which has to land: the generic
        # op amp's limit is smooth for that reason (the SVF)
        start, stop_f, pts = bench.ac
        lines += ["", f".ac dec {pts} {start} {stop_f}", ".end"]
    else:
        stop, step = bench.tran
        # the step is also the maximum step: left to itself the simulator
        # stepped a 1.1 MHz buck at up to stop/50, and read 55 mV of ripple
        # where there is 4 (buck-ap63203-3v3)
        lines += ["", f".tran {step} {stop} 0 {step}" + ("" if bench.tran_op else " uic")]
        tone = bench.tone
        if tone:
            # the same THD for another simulator's log: ngspice ignores this line under a.
            # control run and takes its `fourier` from run.cir instead
            vs = " ".join(f"v({node(p).lower()})" for p in bench.probes if p != ground and not p.startswith("i:"))
            if vs:
                lines.append(f".four {tone:g} " + (f"{bench.harmonics} " if bench.harmonics else "") + vs)
        lines.append(".end")
    vectors = {p: (f"@r{p[2:].lower()}[i]" if p.startswith("i:") else (f"vdb({node(p).lower()})" if bench.ac else f"v({node(p).lower()})")) for p in probes}
    return Deck("\n".join(lines) + "\n", ground, probes, vectors, in_deck, models, guesses, left_out, includes,
                elements=elements, sealed=sealed, unnoised=unnoised, harmonics=bench.harmonics)


def noise_file(p: str) -> str:
    """Where a noise bench's densities for probe p are written."""
    return f"noise_{node(p)}.txt"


def run_file(deck: Deck, netlist: str, tone: float | None = None) -> str:
    """ngspice's side: include the netlist, save every element current,
    write the probed vectors by name on one time scale; with a tone, THD at
    it for every probed net, over the last period. A noise bench runs the
    analysis once for each probed net, with every device's share (the last
    1), and writes each run's densities to its own file: ngspice numbers
    its plots as they are made, the densities odd, the totals even."""
    if deck.noise:
        start, stop_f, pts, src = deck.noise
        runs = []
        for k, p in enumerate(deck.probes):
            runs += [f"noise {deck.vectors[p]} {src} dec {pts} {start} {stop_f} 1", f"setplot noise{2 * k + 1}", f"wrdata {noise_file(p)} all"]
        return "\n".join([f"* ngspice run of {netlist}, written by sim", f'.include "{netlist}"',
                          ".control", "set filetype=ascii", "set wr_vecnames", "set wr_singlescale", *runs, "quit", ".endc", ".end"]) + "\n"
    # nfreqs counts the fundamental and DC: the 2nd to the Nth harmonic is N + 1
    four = ([f"set nfreqs={deck.harmonics + 1}"] if deck.harmonics else []) \
        + [f"fourier {tone:g} " + " ".join(v for p, v in deck.vectors.items() if not p.startswith("i:"))] if tone else []
    return "\n".join([f"* ngspice run of {netlist}, written by sim", f'.include "{netlist}"', ".options savecurrents",
                      ".control", "set filetype=ascii", "set wr_vecnames", "set wr_singlescale", "run", *four,
                      "wrdata out.txt " + " ".join(deck.vectors[p] for p in deck.probes), "quit", ".endc", ".end"]) + "\n"


def write(deck: Deck, work: Path, name: str, tone: float | None = None) -> Path:
    """NAME.cir, run.cir and any filed model into work/; the netlist's path."""
    work.mkdir(parents=True, exist_ok=True)
    net = work / f"{name}.cir"
    net.write_text(deck.netlist)
    (work / "run.cir").write_text(run_file(deck, net.name, tone))
    for fname, text in deck.includes.items():
        (work / fname).write_text(text)
    return net
