# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The bench file, docs/sim.txt beside the circuit: what to drive, what
to set, what to look at, what to require. One statement per line, `#`
comments. Every net and ref named here must be in the circuit; sim
refuses a bench that names one it does not have. `sim init` drafts
one from the circuit file.

    tran 3s 0.2ms              analysis: stop, step (SPICE units); the run starts from zero, every capacitor empty
    tran 6ms 0.5us op          ... or from the operating point, every capacitor charged: a tone through a circuit
                               whose coupling capacitors take seconds to settle
    window 1.5s 3s             measure over this span (default: the last half)
    ground GND                 the net that is node 0 (default: a net named GND, else 0V, VSS)
    source VCC 12              DC source from net VCC to ground
    source IN sin 6 1 100      sin(offset amplitude frequency) on net IN; what follows is SPICE's own:
                               delay, damping, phase in degrees (sin 0 1 1000 0 0 -0.061)
    source CC1 5 via 56k       a source through a series resistor (a host's pull-up)
    load +5V 100               a resistor from net +5V to ground, in place of what has no model
    set RV1 0.1                pot wiper at 10 % of the track from pin 1
    start EM 2.25              where the operating-point search begins for a net (.nodeset)
    settle 1s                  an ac bench whose operating point ngspice cannot find from zero starts
                               it from a transient this long, run from zero (default 1s)
    temp 85                    the circuit's temperature in °C (default ngspice's 27); a filed model
                               that follows temperature (a thermistor, a platinum sensor) reads it
    set JP1 open|closed        jumper or switch
    set C7 4.5u                a resistor, capacitor or inductor at this value in place of the part's:
                               a ceramic under its bias, a tolerance's end
    model U1 opamp gbw=3meg    a generic model by ref, over the filed or guessed one
    model U1 lib ../standins/X a model kept with the design, over the filed one: a folder holding
                               spice/model.lib and spice/pins.md as a filed part does, from the bench's folder
    subckt ../h.cable.lib NAME +5V TX - GND   a network kept in a file, put between nets of the circuit: a
                               SPICE library from the bench's folder, the .subckt in it, then one net a pin
                               in the subckt's own order; `-` leaves a pin open. The wires between two
                               boards (`sim cable --spice`), a board's copper
    probe TRI SQ               nets to write out; the report gives each one's measures, required or not
    require freq(TRI) 0.4 0.6  a measure inside [lo, hi]; freq vpp max min mean duty
    require max(HYST) < 8      or one-sided
    require i(R4) 2m 5m        the current through a resistor of the circuit, amps
    require thd(BP) < 3        distortion in percent at the sin source's frequency, over the run's last
                               period (ngspice's fourier; the deck carries the same as .four)
    harmonics 20               how many harmonics thd counts, the 2nd to this one (default 9)
    options reltol=1e-6        ngspice's .options, as written: distortion far under a percent wants
                               reltol=1e-6 abstol=1e-13 vntol=1e-10 and a step of a 2000th of the period
    source CV pulse 0 2 20m 5m 5m 40m 200m   pulse(low high delay rise fall width period): a CV step, a gate

    ac 1 50k [25]              a frequency sweep in place of tran, points a decade; the op point must land
    source SIG ac [1]          the swept input, 1 V; a `sin` source in an ac bench is its offset and amplitude
    require peak(BP) 300 320   ac measures, gains in dB: peak (Hz of the largest gain), f3 (Hz where the
                               gain first falls 3 dB under its start), gain (dB at the start), max min

    noise 20 20k [25]          the circuit's own noise at each probed net over this band, in place of tran,
                               points a decade: every resistor and semiconductor about the operating point.
                               The report says which parts it comes from, and which parts' models add none
    model U1 opamp en=5n in=0.5p fc=100   a generic op amp's noise, which it lacks unless given: en V/rtHz
                               in series with its + input, in A/rtHz at each input, fc the 1/f corner of en
                               in Hz; the datasheet's figures, taken as the part's at 27 C
    source SIG ac              in a noise bench, the input: it holds SIG still, as a source with no
                               resistance of its own, and the noise is also given as it would be at SIG
    require noise(OUT) < 30u   noise measures, volts rms over the band: noise, anoise (A-weighted), and
                               inoise (the noise as it would be at that input)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MEASURES = ("freq", "vpp", "max", "min", "mean", "duty", "thd", "peak", "f3", "gain", "noise", "anoise", "inoise")
AC_MEASURES = ("peak", "f3", "gain", "max", "min")
NOISE_MEASURES = ("noise", "anoise", "inoise")
SOURCE_KINDS = ("dc", "sin", "pulse", "ac")


@dataclass
class Require:
    fn: str
    net: str            # a net name, or "i:REF" for a current
    lo: float | None
    hi: float | None
    text: str


@dataclass
class Source:
    net: str
    kind: str           # dc | sin | pulse
    args: list[str]
    via: str | None = None      # a series resistor between the source and the net


@dataclass
class Bench:
    tran: tuple[str, str] = ("1s", "1ms")
    tran_op: bool = False                        # the transient starts from the operating point, not from zero
    harmonics: int | None = None                 # how many harmonics thd counts (ngspice's default is 9)
    options: list[str] = field(default_factory=list)   # .options words, as written
    ac: tuple[str, str, int] | None = None       # start, stop, points a decade: a sweep in place of tran
    noise: tuple[str, str, int] | None = None    # start, stop, points a decade: the circuit's own noise, in place of tran
    path: Path | None = None                     # the bench file: a `model REF lib DIR` is read from its folder
    window: tuple[str, str] | None = None
    settle: str = "1s"
    temp: float | None = None                    # °C: .options temp
    ground: str | None = None
    sources: list[Source] = field(default_factory=list)
    loads: list[tuple[str, str]] = field(default_factory=list)
    starts: list[tuple[str, str]] = field(default_factory=list)      # net, volts: a .nodeset
    sets: dict[str, float | str] = field(default_factory=dict)      # a pot's fraction, or open|closed
    models: dict[str, tuple[str, dict]] = field(default_factory=dict)
    subckts: list[tuple[str, str, list[str]]] = field(default_factory=list)   # file, .subckt name, a net (or "-") a pin
    probes: list[str] = field(default_factory=list)
    requires: list[Require] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def tone(self) -> float | None:
        """The first sin source's frequency: what a thd measure is taken at.
        A sin at zero amplitude is silence (the feedthrough benches), not a tone."""
        s = next((s for s in self.sources if s.kind == "sin" and len(s.args) > 2 and quantity(s.args[1]) != 0), None)
        return quantity(s.args[2]) if s else None

    @property
    def nets(self) -> list[str]:
        """Every net the bench names, in order of first mention."""
        seen: list[str] = []
        for n in ([self.ground] if self.ground else []) + [s.net for s in self.sources] + [n for n, _ in self.loads] + [n for n, _ in self.starts] \
                + [n for _, _, nets in self.subckts for n in nets] + self.probes:
            if n and n != "-" and not n.startswith("i:") and n not in seen:
                seen.append(n)
        return seen


def seconds(s: str) -> float:
    """'3s', '0.2ms', '6m', '0.5u': a time with its unit, or SPICE's bare prefix."""
    m = re.match(r"^([\d.]+)\s*(s|ms|us|ns|m|u|n)?$", s.strip().lower())
    if not m:
        raise SystemExit(f"cannot read a time from {s!r}")
    return float(m.group(1)) * {"s": 1, "ms": 1e-3, "us": 1e-6, "ns": 1e-9, "m": 1e-3, "u": 1e-6, "n": 1e-9, None: 1}[m.group(2)]


def quantity(s: str) -> float:
    """'2m' -> 0.002, '4.8' -> 4.8, '-0.3' -> -0.3, '1meg' -> 1e6: sch's
    value reader, which is what reads a part's value too."""
    from sch import values
    t = s.strip()
    sign = -1.0 if t.startswith("-") else 1.0
    t = t.lstrip("+-")
    if t.lower().endswith("meg"):
        t = t[:-3] + "M"
    q = values.parse(t)
    if q is None:
        raise ValueError(s)
    return sign * q[0]


def _source(w: list[str]) -> Source:
    """source NET [dc] V | sin a b c | pulse ... [via R]"""
    via = None
    if "via" in w:
        i = w.index("via"); via = w[i + 1]; w = w[:i]
    kind = w[1].lower() if len(w) > 1 and w[1].lower() in SOURCE_KINDS else "dc"
    args = w[2:] if len(w) > 1 and w[1].lower() in SOURCE_KINDS else w[1:]
    if not args:
        if kind != "ac":
            raise ValueError
        args = ["1"]                                # the swept input is 1 V unless said
    return Source(w[0], kind, args, via)


def load(path: Path) -> Bench:
    b = Bench(path=path)
    for raw in path.read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "?" in line:
            raise SystemExit(f"{path.name}: fill in {line!r} from the plan and the parts' datasheets (a `sim init` draft leaves a ? where the design must say)")
        w = line.split()
        v = w[0].lower()
        try:
            if v == "tran":
                b.tran = (w[1], w[2])
                seconds(w[1]), seconds(w[2])
                if len(w) > 3 and w[3].lower() != "op" or len(w) > 4:
                    raise ValueError
                b.tran_op = len(w) > 3
            elif v == "harmonics":
                b.harmonics = int(w[1])
                if b.harmonics < 2:
                    raise ValueError
            elif v == "options":
                if len(w) < 2 or any("=" not in o and not o.isalnum() for o in w[1:]):
                    raise ValueError
                b.options += w[1:]
            elif v == "ac":
                b.ac = (w[1], w[2], int(w[3]) if len(w) > 3 else 25)
            elif v == "noise":
                quantity(w[1]); quantity(w[2])
                b.noise = (w[1], w[2], int(w[3]) if len(w) > 3 else 25)
            elif v == "window":
                b.window = (w[1], w[2])
            elif v == "settle":
                seconds(w[1])
                b.settle = w[1]
            elif v == "temp":
                b.temp = float(w[1])
            elif v == "ground":
                b.ground = w[1]
            elif v == "source":
                b.sources.append(_source(w[1:]))
            elif v == "load":
                b.loads.append((w[1], w[2]))
            elif v == "start":
                quantity(w[2])
                b.starts.append((w[1], w[2]))
            elif v == "set":
                b.sets[w[1]] = w[2].lower() if w[2].lower() in ("open", "closed") else quantity(w[2])
            elif v == "model" and w[2].lower() == "lib":
                b.models[w[1]] = ("lib", {"dir": w[3]})
            elif v == "model":
                params = dict(p.split("=", 1) for p in w[3:])
                b.models[w[1]] = (w[2].lower(), params)
            elif v == "subckt":
                if len(w) < 4:
                    raise ValueError
                b.subckts.append((w[1], w[2], w[3:]))
            elif v == "probe":
                b.probes += w[1:]
            elif v == "require":
                m = re.match(r"^(\w+)\((\S+)\)$", w[1])
                if not m:
                    raise ValueError
                fn, net = m.group(1).lower(), m.group(2)
                if fn == "i":
                    fn, net = "mean", "i:" + net          # a current is the mean through the window
                if fn not in MEASURES:
                    raise ValueError
                lo, hi = (None, quantity(w[3])) if w[2] in ("<", "<=") else (quantity(w[3]), None) if w[2] in (">", ">=") else (quantity(w[2]), quantity(w[3]))
                b.requires.append(Require(fn, net, lo, hi, line))
            else:
                b.notes.append(f"{path.name}: unknown statement {v!r}: {line}")
        except (IndexError, ValueError):
            raise SystemExit(f"{path.name}: cannot read {line!r}; `sim help-bench` shows the bench file")
    for r in b.requires:
        if r.net not in b.probes:
            b.probes.append(r.net)
    return b
