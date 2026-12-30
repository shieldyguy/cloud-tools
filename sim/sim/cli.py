# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sim DESIGN [--bench FILE] [--deck] — run a circuit file through ngspice and check its requirements

    sim DESIGN                    the design folder or any of its files; docs/sim.txt is the bench
    sim DESIGN --bench other.txt  another bench
    sim DESIGN --deck             write the deck and stop; nothing is run
    sim init DESIGN               draft docs/sim.txt for the question the plan asks (a sentence
                                  ending in ?), copied off the circuit file; no question, no bench.
                                  A pasted block's benches go to docs/answered/ as records.
                                  A part with no model is named at init (# NO MODEL), with the
                                  `parts model` line that files one; each ? left says where it comes from
    sim help-bench                the bench file's statements
    sim cable H.cable [--spice]   the wires between two boards as ohms, nH and pF, and a SPICE
                                  block of them (`sim cable --help`)

The circuit file is the netlist; the bench says what drives it, what
is set (pots, jumpers), what to probe, and what to require of each
probe as a range. A bench is one analysis: a transient, an `ac` sweep,
or `noise`, the circuit's own noise at each probe with the parts it
comes from. A bench that names a net or a part the circuit does
not have is refused. A part with a filed model (parts/PART/spice/) is
simulated with it; next comes the part's model in the cloud-spice
library ($CLOUD_SPICE, else cloud-spice beside $CLOUD_PARTS, else
~/cloud-spice), found by part number; otherwise a generic model stands
in and the report names it as a guess; a part with none of these is
left out and named.
docs/sim.txt's run lands in build/sim/: NAME.cir (the netlist, a plain
opens it as it is), run.cir (ngspice's driver), out.txt, ngspice.log
and report.txt. Any other bench lands in
build/sim/STEM/ (docs/sim-osc.txt in build/sim/osc/), so two benches of
one design run at once without sharing a file; `sch status` reads
each bench's report. Exit
1 when a requirement fails, a probe cannot be measured, or the bench
does not fit the circuit.

ngspice runs niced: this is a workstation. Two sims at a time at
most, machine-wide: sim takes one of two slots before ngspice starts
(sim/sim/slot.py) and a third waits, saying who
holds them; --no-wait exits 2 naming them instead. A bench that runs over
about five minutes wants a looser step or a shorter stop before more runs.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def _nice() -> None:
    try:
        os.nice(10)
    except OSError:      # already as low as a process goes: a caller niced twice (macOS refuses at 20)
        pass


def ngspice() -> str | None:
    # $NGSPICE, PATH, the build cloud/bootstrap.sh unpacks and links into vendor/
    # (a shell that has not read env.sh has neither the variable nor the PATH), then
    # the two places a Mac keeps one
    vendor = Path(__file__).resolve().parents[2] / "vendor" / "ngspice-install" / "bin" / "ngspice"
    for c in (os.environ.get("NGSPICE"), shutil.which("ngspice"), str(vendor),
              "/opt/homebrew/bin/ngspice", "/usr/local/bin/ngspice"):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


class Report:
    def __init__(self, path: Path, root: Path | None = None):
        self.path, self.lines = path, []
        self.root = root

    def shown(self, p: Path) -> str:
        """A path as the report prints it: from the design's folder, wherever
        sim ran from. Printed from the cwd, a block's tracked report.txt
        changed with every run from another folder (svf run 5, row 33)."""
        try:
            return str(Path(p).resolve().relative_to(Path(self.root).resolve())) if self.root else str(p)
        except ValueError:
            return str(p)

    def add(self, *lines: str) -> None:
        self.lines += lines

    def finish(self, code: int) -> int:
        if getattr(self, "slot", None):
            self.slot.release()                                   # the ngspice slot, as soon as the runs are done
        self.path.parent.mkdir(parents=True, exist_ok=True)
        print("\n".join(self.lines))
        self.path.write_text("\n".join(self.lines) + "\n")
        return code


def run(design: Path, bench_path: Path | None = None, deck_only: bool = False, open_gui: bool = False, wait: bool = True) -> int:
    from sch import circuit as cf, library
    from sch.project import project
    from . import bench as BN, deck as DK, measure as MS
    pj = project(design)
    circ_path = pj.circuit
    if not circ_path.exists():
        raise SystemExit(f"no circuit file at {circ_path}")
    bpath = bench_path or (circ_path.parent / "sim.txt")
    if not bpath.exists():
        raise SystemExit(f"no bench at {bpath}: `sim init {design}` drafts one (`sim help-bench` for the statements)")
    circ = cf.load(circ_path, library.fetch)
    bench = BN.load(bpath)
    work = workdir(pj.root, bpath, circ_path.parent / "sim.txt")
    rep = Report(work / "report.txt", pj.root)
    # the netlist hash, so `sch status` can tell a near line or a plan edit from a changed value
    rep.add(f"circuit: {circ_path.name}, bench: {bpath.name}, netlist {cf.netlist_sha(circ_path)}")
    resolved = DK.kinds_of(circ, bench)
    problems = DK.check(circ, bench, {ref: k for ref, (k, _, _) in resolved.items()})
    if bench.ac:
        problems += [f"{p[2:]}: a current is a transient measure, not an ac one" for p in bench.probes if p.startswith("i:")]
        problems += [f"{r.text}: {r.fn} is a transient measure; an ac bench measures {' '.join(BN.AC_MEASURES)}" for r in bench.requires if r.fn not in BN.AC_MEASURES]
    elif bench.noise:
        problems += [f"{p[2:]}: a current is a transient measure, not a noise one" for p in bench.probes if p.startswith("i:")]
        problems += [f"{r.text}: {r.fn} is not a noise measure; a noise bench measures {' '.join(BN.NOISE_MEASURES)}" for r in bench.requires if r.fn not in BN.NOISE_MEASURES]
        if not any(s.kind in ("ac", "sin") for s in bench.sources):
            problems += [f"{r.text}: inoise is the noise as it would be at an input, and the bench names none (`source NET ac`)" for r in bench.requires if r.fn == "inoise"]
    elif any(r.fn in ("peak", "f3", "gain") for r in bench.requires):
        problems += [f"{r.text}: {r.fn} is an ac measure; the bench has no `ac` line" for r in bench.requires if r.fn in ("peak", "f3", "gain")]
    if not bench.noise:
        problems += [f"{r.text}: {r.fn} is a noise measure; the bench has no `noise` line" for r in bench.requires if r.fn in BN.NOISE_MEASURES]
    if any(r.fn == "thd" for r in bench.requires) and bench.tone is None:
        problems += [f"{r.text}: thd is taken at a sin source's frequency, and the bench has no sin source" for r in bench.requires if r.fn == "thd"]
    if problems:
        rep.add(*[f"FAIL bench: {p}" for p in problems], f"NOT DONE: the bench does not fit the circuit  ({rep.shown(rep.path)})")
        return rep.finish(1)
    deck = DK.build(circ, bench, circ.title or pj.name, resolved)
    netlist = DK.write(deck, work, pj.name, tone=None if (bench.ac or bench.noise) else bench.tone)
    rep.add(f"deck:    {rep.shown(netlist)}")
    rep.add(*[f"model:   {m}" for m in deck.models], *[f"guess:   {g}" for g in deck.guesses],
            *[f"left out: {g}" for g in deck.left_out], *[f"bench:   {n}" for n in bench.notes])
    if deck_only:
        rep.add("not run (--deck)")
        return rep.finish(0)
    exe = ngspice()
    if not exe:
        rep.add(f"FAIL sim: ngspice is not installed (looked at $NGSPICE, PATH, "
                f"vendor/ngspice-install, /opt/homebrew/bin, /usr/local/bin); "
                f"the deck is written and not run: {rep.shown(netlist)}")
        return rep.finish(1)
    from . import slot as SL
    try:
        rep.slot = SL.take(f"{pj.root} {bpath.name}", wait=wait)
    except SL.Busy as e:
        print(e, file=sys.stderr)
        return 2
    out = work / (DK.noise_file(deck.probes[0]) if deck.noise and deck.probes else "out.txt")
    for old in [work / "out.txt"] + [work / DK.noise_file(p) for p in deck.probes]:
        if old.exists():
            old.unlink()
    r = subprocess.run([exe, "-b", "run.cir"], cwd=str(work), preexec_fn=_nice, capture_output=True, text=True, timeout=600)
    (work / "ngspice.log").write_text(r.stdout + r.stderr)
    if (bench.ac or bench.noise) and _fell_back(r):
        # ngspice found no operating point from zero and swept about a
        # 10 us pseudo-transient instead: garbage. A transient from zero
        # always runs; its last sample is where the op search starts, and
        # the sweep is rerun on that (the OTA SVF's expo servo)
        how = settle(exe, work, netlist, deck, circ, bench)
        rep.add(f"op:      {how}")
        r = subprocess.run([exe, "-b", "run.cir"], cwd=str(work), preexec_fn=_nice, capture_output=True, text=True, timeout=600)
        (work / "ngspice.log").write_text(r.stdout + r.stderr)
        if _fell_back(r):
            rep.add(f"FAIL sim: no operating point, even from the settled state; see {rep.shown(work / 'ngspice.log')}")
            return rep.finish(1)
    # fourier's answer, by the bench's name for each vector: "Fourier analysis for v(bp):" ... "THD: 2.1 %"
    by_vector = {v.lower(): p for p, v in deck.vectors.items()}
    thd_of = {by_vector[vec.lower()]: float(pct) for vec, pct in re.findall(r"Fourier analysis for (\S+):.*?THD:\s*([0-9.eE+-]+)\s*%", r.stdout, re.S)
              if vec.lower() in by_vector}
    if not out.exists():
        tail = [l for l in (r.stdout + r.stderr).splitlines() if "error" in l.lower()][-4:]
        rep.add("FAIL sim: ngspice wrote nothing; " + ("; ".join(tail) if tail else f"see {rep.shown(work / 'ngspice.log')}"))
        return rep.finish(1)
    failed = 0
    if deck.noise:
        return _noise(rep, bench, deck, work, MS, DK, open_in_ltspice(netlist) if open_gui else None)
    data = MS.read_wrdata(out)
    series = {p: data.get(deck.vectors[p], []) for p in deck.probes}
    if bench.ac:
        # the whole sweep is the window; gains are dB against the source's 1 V
        pick = lambda p: series.get(p, [])
        rep.add(f"sweep:   {bench.ac[0]} to {bench.ac[1]} Hz, {bench.ac[2]} points a decade, dB against the ac source")
        for p in deck.probes:
            s = series[p]
            if not s:
                rep.add(f"FAIL probe: {p} has no points in the sweep"); failed += 1; continue
            g, pk, f3 = MS.measure("gain", s), MS.measure("peak", s), MS.measure("f3", s)
            rep.add(f"probe:   {p:10} gain {g:7.1f} dB  peak {pk:9.1f} Hz at {MS.measure('max', s):6.1f} dB  f3 {'-' if f3 is None else f'{f3:.1f}':>9} Hz  at {bench.ac[1]}: {s[-1][1]:6.1f} dB")
    else:
        stop = BN.seconds(bench.tran[0])
        t0, t1 = (BN.seconds(bench.window[0]), BN.seconds(bench.window[1])) if bench.window else (stop / 2, stop)
        pick = lambda p: MS.window(series.get(p, []), t0, t1)
        rep.add(f"window:  {t0:g} s to {t1:g} s of {stop:g} s")
        for p in deck.probes:
            s = pick(p)
            if not s:
                rep.add(f"FAIL probe: {p} has no samples in the window"); failed += 1; continue
            if p.startswith("i:"):
                rep.add(f"probe:   {p:10} mean {abs(MS.measure('mean', s)):.4g} A")
                continue
            v = {fn: MS.measure(fn, s) for fn in ("min", "max", "vpp", "mean", "freq", "duty")}
            rep.add(f"probe:   {p:10} min {v['min']:8.3f}  max {v['max']:8.3f}  vpp {v['vpp']:7.3f}  mean {v['mean']:8.3f}  freq {v['freq']:9.4f} Hz  duty {v['duty'] if v['duty'] is None else round(v['duty'], 3)}"
                    + (f"  thd {thd_of[p]:.2f} %" if p in thd_of and thd_of[p] >= 1 else f"  thd {thd_of[p]:.3g} %" if p in thd_of else ""))
    for rq in bench.requires:
        s = pick(rq.net)
        v = thd_of.get(rq.net) if rq.fn == "thd" else (MS.measure(rq.fn, s) if s else None)
        if v is None:
            rep.add(f"FAIL require: {rq.text}: nothing to measure"); failed += 1; continue
        if rq.net.startswith("i:"):
            v = abs(v)                                        # direction is the resistor's pin order; the bench asks for magnitude
        ok = (rq.lo is None or v >= rq.lo) and (rq.hi is None or v <= rq.hi)
        rep.add(f"{'ok      ' if ok else 'FAIL    '} {rq.text}   measured {v:.4g}")
        failed += not ok
    rep.add(("DONE" if not failed else f"NOT DONE: {failed} failed") + f"  ({rep.shown(rep.path)})")
    return rep.finish(1 if failed else 0)


def volts(v: float) -> str:
    """2.84e-05 -> '28.4 uV': a noise voltage as it is said."""
    for scale, unit in ((1.0, "V"), (1e-3, "mV"), (1e-6, "uV"), (1e-9, "nV"), (1e-12, "pV")):
        if abs(v) >= scale:
            return f"{v / scale:.3g} {unit}"
    return f"{v:.3g} V"


def hertz(f: float) -> str:
    return f"{f / 1000:g} kHz" if f >= 1000 else f"{f:g} Hz"


def _noise(rep: Report, bench, deck, work: Path, MS, DK, gui: str | None) -> int:
    """A noise bench's report: at each probed net the rms noise over the band,
    the same A-weighted, the density at the band's ends and at 1 kHz, and the
    parts it comes from by their share of the power. A part simulated by a
    model file that adds nothing, and a generic op amp given no figures, are
    named: their noise is not in the totals."""
    start, stop_f, pts, src = deck.noise
    has_input = src != "V_noise_ref"
    rep.add(f"noise:   {start} to {stop_f} Hz, {pts} points a decade; shares are of the power; A-weighting is IEC 61672's"
            + (f"; referred to {src[2:]} through the gain from it" if has_input else ""))
    failed, measured, silent = 0, {}, dict(deck.sealed)
    for p in deck.probes:
        f = work / DK.noise_file(p)
        data = MS.read_wrdata(f) if f.exists() else {}
        s = data.get("onoise_spectrum", [])
        if len(s) < 2:
            rep.add(f"FAIL probe: {p} has no noise sweep"); failed += 1; continue
        m = {"noise": MS.band_rms(s), "anoise": MS.band_rms(s, MS.a_weight),
             "inoise": MS.band_rms(data.get("inoise_spectrum", [])) if has_input else None}
        measured[p] = m
        spots = [(s[0][0], s[0][1])] + ([(1000.0, MS.at(s, 1000.0))] if s[0][0] < 1000 < s[-1][0] else []) + [(s[-1][0], s[-1][1])]
        rep.add(f"probe:   {p:10} {volts(m['noise'])} rms  {volts(m['anoise'])} A-weighted"
                + (f"  {volts(m['inoise'])} at the input" if m["inoise"] is not None else "")
                + "  density " + ", ".join(f"{volts(v)}/rtHz at {hertz(f0)}" for f0, v in spots))
        # every device's share, summed in power by the part it belongs to
        share: dict[str, float] = {}
        for dev, ser in MS.sources(data).items():
            top = dev.split(".")[1] if "." in dev else dev
            v = MS.band_rms(ser) or 0.0
            if v > 0:
                silent.pop(top, None)
            label = deck.elements.get(top, top)
            share[label] = share.get(label, 0.0) + v * v
        total = m["noise"] ** 2
        ranked = sorted(((v, k) for k, v in share.items() if v > 0), reverse=True)
        if ranked and total > 0:
            shown = ranked[:6]
            rep.add(f"from:    {p:10} " + ",  ".join(f"{k} {volts(v ** 0.5)} ({100 * v / total:.{0 if v >= 0.1 * total else 1}f} %)" for v, k in shown)
                    + (f",  {len(ranked) - len(shown)} more {volts(sum(v for v, _ in ranked[len(shown):]) ** 0.5)}" if len(ranked) > len(shown) else ""))
            got = sum(v for v, _ in ranked)
            if abs(got - total) > 0.02 * total:
                rep.add(f"note:    {p}: the parts' shares add to {volts(got ** 0.5)}, not the total; a device's name hid its share")
    for text in list(silent.values()) + deck.unnoised:
        rep.add(f"quiet:   {text} adds no noise of its own here; the totals are without it")
    for rq in bench.requires:
        v = measured.get(rq.net, {}).get(rq.fn)
        if v is None:
            rep.add(f"FAIL require: {rq.text}: nothing to measure"); failed += 1; continue
        ok = (rq.lo is None or v >= rq.lo) and (rq.hi is None or v <= rq.hi)
        rep.add(f"{'ok      ' if ok else 'FAIL    '} {rq.text}   measured {v:.4g}")
        failed += not ok
    if gui:
        rep.add(gui)
    rep.add(("DONE" if not failed else f"NOT DONE: {failed} failed") + f"  ({rep.shown(rep.path)})")
    return rep.finish(1 if failed else 0)


def workdir(root: Path, bench: Path, main: Path) -> Path:
    """build/sim/ for the main bench, build/sim/STEM/ for any other: two
    benches sharing a folder overwrote each other's deck and out.txt, and
    the second read the first's samples (svf-bjt-3v3)."""
    base = root / "build" / "sim"
    if bench.resolve() == main.resolve():
        return base
    stem = bench.stem.removeprefix("sim-") or bench.stem
    return base / stem


def _fell_back(r) -> bool:
    return "Transient op started" in (r.stdout + r.stderr)


def settle(exe: str, work: Path, netlist: Path, deck, circ, bench) -> str:
    """Run the netlist as a transient from zero for the bench's settle time
    and start the op search from its last sample: every node, the models'
    inner ones too (a nodeset of the nets alone left each op amp's inner
    node at zero, and the search still failed)."""
    from . import bench as BN
    stop = BN.seconds(bench.settle)
    text = netlist.read_text()
    body = re.sub(r"^\.(ac|noise|tran|nodeset|end)\b.*$", "", text, flags=re.M | re.I)
    ctl = [".control", "set filetype=ascii", "set wr_vecnames", "set wr_singlescale",
           f"tran {stop / 2000:g} {stop:g} {stop * 0.999:g} uic", "wrdata settle.txt all", "quit", ".endc", ".end"]
    (work / "settle.cir").write_text(body.rstrip() + "\n" + "\n".join(ctl) + "\n")
    subprocess.run([exe, "-b", "settle.cir"], cwd=str(work), preexec_fn=_nice, capture_output=True, text=True, timeout=600)
    got = work / "settle.txt"
    if not got.exists():
        return f"not found from zero, and the {bench.settle} settle wrote nothing"
    rows = got.read_text().strip().splitlines()
    names, last = rows[0].split(), rows[-1].split()
    pairs = [(n, v) for n, v in zip(names, last) if n != "time" and "#" not in n]
    lines = [l for l in text.splitlines() if not l.lower().startswith(".nodeset")]
    at = next(i for i, l in enumerate(lines) if l.lower().startswith((".ac", ".noise", ".tran")))
    lines[at:at] = [".nodeset " + " ".join(f"v({n})={v}" for n, v in pairs)]
    netlist.write_text("\n".join(lines) + "\n")
    return f"not found from zero; started from a {bench.settle} transient's last sample ({len(pairs)} nodes)"


def rail_volts(name: str) -> float | None:
    """The voltage a power net's name says: +5V 5, +3V3 3.3, -12V -12; a
    VBUS is USB's 5 V. None when the name says nothing."""
    import re
    n = name.upper()
    if n.startswith("VBUS"):
        return 5.0
    m = re.fullmatch(r"([+-]?)(\d+)V(\d*)", n)
    if not m:
        return None
    v = float(f"{m.group(2)}.{m.group(3) or 0}")
    return -v if m.group(1) == "-" else v


def question_numbers(asks: list[str]) -> tuple[tuple[float, str] | None, tuple[float, str] | None]:
    """((volts, words), (amps, words)) the plan's questions give an input
    and a load: "from a 5 V input" (also supply, rail, in), "at 500 mA".
    None for each the questions do not say, or say twice differently."""
    import re
    text = " ".join(asks)
    vs = {(float(m.group(1)), m.group(0)) for m in re.finditer(r"(\d+(?:\.\d+)?)\s*V\s+(?:input|in|supply|rail)\b", text)}
    amps = {}
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(mA|A)\b", text):
        amps.setdefault(float(m.group(1)) / (1000 if m.group(2) == "mA" else 1), m.group(0))
    v = next(iter(vs)) if len({x for x, _ in vs}) == 1 else None
    a = next(iter(amps.items())) if len(amps) == 1 else None
    return v, a


def plan_ranges(plan: str, nets: list[str]) -> dict[str, tuple[float, float, str]]:
    """net -> (lo, hi, clause) for each clause of the plan that names one
    net and one range in volts ("+5V is VBUS through the PTC and the
    B5819W, 4.4 to 4.9 V")."""
    import re
    out: dict[str, tuple[float, float, str]] = {}
    for clause in re.split(r";|\.\s", plan or ""):
        rng = re.findall(r"(-?\d+(?:\.\d+)?)\s*(?:to|-|~)\s*(-?\d+(?:\.\d+)?)\s*V\b", clause)
        named = [n for n in nets if re.search(r"(?<![\w+-])" + re.escape(n) + r"(?![\w])", clause)]
        if len(rng) == 1 and len(named) == 1 and named[0] not in out:
            out[named[0]] = (float(rng[0][0]), float(rng[0][1]), clause.strip())
    return out


def _rails(circ, resolved, ground: str | None) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """(made, past). made: power net -> how the circuit makes it from another
    power net, through a diode (and parts sim leaves out); such a rail is
    loaded, not sourced. past: net -> (power net, ref) for a net beyond a
    two-pin part with no model on a sourced rail (a PTC): sim leaves the part
    out, so the source goes past it as well (thermo's F1)."""
    from . import models as M
    on: dict[str, list[tuple[str, str]]] = {n.name: list(n.pins) for n in circ.nets}
    net_of = {(r, p): n for n, pins in on.items() for r, p in pins}
    power = [n.name for n in circ.nets if n.power and n.name != ground]
    made: dict[str, str] = {}
    past: dict[str, tuple[str, str]] = {}

    def step(net):
        """(ref, far net, through a diode?) for each two-pin part on net that carries a rail."""
        for ref, _pin in on.get(net, []):
            part = circ.parts[ref]
            pins = [p.number for p in part.comp.symbol.pins]
            if len(pins) != 2:
                continue
            kind = resolved[ref][0]
            here = next(p for p in pins if net_of.get((ref, p)) == net)
            there = net_of.get((ref, next(p for p in pins if p != here)))
            if not there or there == ground:
                continue
            if kind is None:
                yield ref, there, False
            elif kind in ("diode", "schottky"):
                r = M.roles(kind, [(p.number, p.name) for p in part.comp.symbol.pins])
                if r.get("a") and r["a"][0][1] == here:
                    yield ref, there, True

    for src in power:
        seen, todo = {src}, [(src, [], False)]
        while todo:
            net, path, diode = todo.pop()
            for ref, far, d in step(net):
                if far in seen:
                    continue
                seen.add(far)
                if far in power:
                    if diode or d:
                        made.setdefault(far, f"{src} through {', '.join(path + [ref])}")
                    continue
                if not (diode or d):
                    past.setdefault(far, (src, ref))
                todo.append((far, path + [ref], diode or d))
    return made, {n: v for n, v in past.items() if n not in made}


def _driven(circ, resolved) -> dict[str, str]:
    """net -> the output pin that drives it, for each part sim models with
    an output (an op amp's OUT). Such a net is solved, not sourced: a
    source on VREF fought the svf's buffer U1A (svf run 3)."""
    from . import models as M
    out: dict[str, str] = {}
    net_of = {(r, p): n.name for n in circ.nets for r, p in n.pins}
    for ref, (kind, _how, _fm) in resolved.items():
        if kind is None:
            continue
        pins = [(p.number, p.name) for p in circ.parts[ref].comp.symbol.pins]
        for _unit, num in M.roles(kind, pins).get("out", []):
            n = net_of.get((ref, num))
            if n:
                out.setdefault(n, f"{ref}.{num}")
    return out


NO_MODEL = "# NO MODEL:"


def draft(design: Path) -> tuple[Path, str | None]:
    """A bench for the questions the plan asks (its sentences ending in ?),
    copied off the circuit file; None when the plan asks nothing. A sim
    answers a question nobody knows the answer to: a block's
    bench answered its own when the block was made, and a design made of
    blocks asks only where blocks meet, a value changed, or a load a block
    never saw. Copied: a source per power net at the voltage its name says
    (none on a net an op amp drives), a load on a rail the circuit makes
    from another (through a diode), the source moved past a part sim
    leaves out, a set per pot and switch. Probed and required: the nets the
    questions name, with the ranges the plan and the flags give them; the
    flagged nets when a question names none. A ? stands where only the
    design can say; the bench refuses to load until each is filled."""
    import re
    from sch import circuit as cf, library
    from sch.project import project
    from . import deck as DK, bench as BN
    pj = project(design)
    circ = cf.load(pj.circuit, library.fetch)
    asks = cf.questions(getattr(circ, "plan", ""))
    if not asks:
        return pj.circuit.parent / "sim.txt", None
    ground = DK.ground_of(circ, BN.Bench())
    terms: dict[str, tuple[str, str]] = getattr(circ, "terminals", None) or {}      # net -> (in|out|inout|"", caption)
    resolved = DK.kinds_of(circ, BN.Bench())
    made, past = _rails(circ, resolved, ground)
    driven = _driven(circ, resolved)
    names = [n.name for n in circ.nets if n.name != ground]
    named = lambda text: [n for n in names if re.search(r"(?<![\w+-])" + re.escape(n) + r"(?![\w])", text)]
    focus = [n for q in asks for n in named(q)]
    focus = list(dict.fromkeys(focus))
    ranges = plan_ranges(getattr(circ, "plan", ""), names)
    if focus:
        ranges = {n: r for n, r in ranges.items() if n in focus}
        terms_req = {n: t for n, t in terms.items() if n in focus}
    else:
        terms_req = terms
    lines = [f"# {pj.name}'s bench, drafted by `sim init` from {pj.circuit.name} for the plan's question" + ("s:" if len(asks) > 1 else ":")]
    lines += [f"#   {q}" for q in asks]
    lines += ["# Every line is copied from the circuit file. Fill each ? from the plan and the parts'",
              "# datasheets, never from a run. `sim help-bench` for the statements, `sim` to run it.",
             "tran 10ms 10us                 # stop, step: enough for a DC block; an oscillator needs its periods"]
    if ground is None:
        lines.append("ground ?                       # no net is named GND, 0V or VSS")
    # a chip with no model is left out of the deck: said here, at init, not
    # first by the run's measured 0 (block#13: an LDO bench drafted happily)
    bypassed = {ref for _src, ref in past.values()}
    for ref, (kind, how, fm) in sorted(resolved.items()):
        if kind is None and fm is None and ref not in bypassed:
            mpn = circ.parts[ref].comp.mpn or circ.parts[ref].ident
            lines.append(f"{NO_MODEL} {ref} ({mpn}) has no model: the run leaves it out, so this bench cannot answer "
                         f"what passes through it until `parts model {mpn} FILE.lib` files the vendor's")

    def volts(name):
        v = rail_volts(name)
        return "?" if v is None else f"{v:g}"
    sourced: list[str] = []
    for n in circ.nets:
        if n.power and n.name != ground:
            d, cap = terms.get(n.name, ("", ""))
            if n.name in driven:
                lines.append(f"# {n.name}: driven by {driven[n.name]} on the sheet, so no source: the run solves it")
                continue
            if n.name in made:
                lines.append(f"load {n.name} ?                   # made here from {made[n.name]}: the draw on it")
                continue
            lines.append(f"source {n.name} {volts(n.name)}" + (f"                 # flag {n.name} {d} \"{cap}\"" if cap else "                 # power net"))
            sourced.append(n.name)
    for far, (src, ref) in past.items():
        lines.append(f"source {far} {volts(src)}                 # {src} past {ref} ({circ.parts[ref].comp.mpn}), which has no model and is left out")
        sourced.append(far)
    # the question's own numbers: "from a 5 V input" is the in flag's source,
    # "at 500 mA" the out flag's load. sim init drafted `source IN ?` and no
    # load beside a plan that said both (block2#5)
    said_in, said_amps = question_numbers(asks)
    ins = [n for n, (d, _c) in terms.items() if d == "in" and n not in sourced and n != ground]
    if said_in is not None and len(ins) > 1:
        # several in flags (IN and an EN): the one whose caption's range holds the volts
        def holds(cap):
            r = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:to|-|~)\s*(-?\d+(?:\.\d+)?)\s*V\b", cap or "")
            return bool(r) and float(r.group(1)) <= said_in[0] <= float(r.group(2))
        ins = [n for n in ins if holds(terms[n][1])]
    for name, (d, cap) in terms.items():
        if d == "in" and name not in sourced and name != ground:
            flag = f"flag {name} in \"{cap}\"" if cap else f"flag {name} in"
            if said_in is not None and ins == [name]:
                lines.append(f"source {name} {said_in[0]:g}                 # the question: \"{said_in[1]}\"; {flag}")
            else:
                lines.append(f"source {name} ?                 # {flag}")
            sourced.append(name)
    outs = [n for n, (d, _c) in terms.items() if d == "out" and n not in sourced and n not in made and n not in driven and n != ground]
    if said_amps is not None and len(outs) == 1:
        name = outs[0]
        cap = terms[name][1]
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*V\b(?!\s*(?:to|-|~))", cap or "")
        v = float(m.group(1)) if m and not re.search(r"\d\s*(?:to|-|~)\s*" + re.escape(m.group(1)), cap) else rail_volts(name)
        if v:
            lines.append(f"load {name} {v / said_amps[0]:.3g}                 # the question: \"{said_amps[1]}\" at {v:g} V (flag {name} out \"{cap}\")")
        else:
            lines.append(f"load {name} ?                 # the question: \"{said_amps[1]}\": ohms = the volts on {name} / {said_amps[0]:g} A")
    for ref, (kind, how, fm) in resolved.items():
        if kind == "pot":
            lines.append(f"set {ref} 0.5                     # pot {circ.parts[ref].comp.mpn}: the wiper's fraction of the track from pin 1")
        elif kind == "switch":
            lines.append(f"set {ref} open                    # switch {circ.parts[ref].comp.mpn}: open|closed")
    probes = focus or [t for t in terms if t != ground] or [n.name for n in circ.nets if n.name != ground and not n.power]
    probes += [n for n in ranges if n not in probes]
    if probes:
        lines.append("probe " + " ".join(probes) + ("          # the nets the question names" if focus else
                                                    "          # the flagged nets" if terms else "          # every net; keep the ones that matter"))
    for name, (lo, hi, clause) in ranges.items():
        lines.append(f"require min({name}) > {lo:g}                 # the plan: \"{clause}\"")
        lines.append(f"require max({name}) < {hi:g}                 # the plan")
    for name, (d, cap) in terms_req.items():
        if d == "in" or name == ground or name in ranges:
            continue
        m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:to|-|~)\s*(-?\d+(?:\.\d+)?)\s*V?\b", cap or "")
        note = f"                 # flag {name} {d} \"{cap}\"" if cap else f"                 # flag {name} {d}".rstrip()
        if m:
            lines.append(f"require min({name}) > {m.group(1)}" + note)
            lines.append(f"require max({name}) < {m.group(2)}" + note)
        else:
            lines.append(f"require mean({name}) ? ?" + note)
    for q in asks:
        if not named(q):
            lines.append(f"require mean(?) ? ?                 # the question: \"{q}\"")
    if focus and not any(l.startswith("require") for l in lines):
        lines.append(f"require mean({focus[0]}) ? ?                 # the question: \"{asks[0]}\"")
    return pj.circuit.parent / "sim.txt", "\n".join(lines) + "\n"


def main(argv=None) -> int:
    import argparse
    from . import bench as BN
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("help-bench", "--help-bench"):
        print(BN.__doc__.strip()); return 0
    if argv[0] == "cable":
        from . import cable
        return cable.main(argv[1:])
    if argv[0] == "init":
        ap = argparse.ArgumentParser(prog="sim init", description=draft.__doc__)
        ap.add_argument("design", help="the design folder or any of its files")
        ap.add_argument("--force", action="store_true", help="overwrite a bench that exists")
        a = ap.parse_args(argv[1:])
        from sch import paste as PS
        from sch.project import project
        pj = project(Path(a.design))
        for name, block, benches in PS.pasted_benches(pj.circuit):
            for note in PS.carry_answered(pj.circuit.parent, name, block, benches, force=a.force):
                print(note)
        path, text = draft(Path(a.design))
        if text is None:
            print(f"no bench: {pj.circuit.name}'s plan asks no question. A sim answers one nobody knows the answer to "
                  "(two blocks meeting, a value changed, a load a block never saw); ask it in the plan as a sentence ending in ?")
            return 0
        if path.exists() and not a.force:
            raise SystemExit(f"{path} exists; --force to overwrite it, or edit it")
        path.write_text(text)
        print(text, end="")
        import re
        code = [re.split(r"(?:^|(?<=\s))#", l, maxsplit=1)[0] for l in text.splitlines()]
        holes = any("?" in l for l in code)
        print(f"wrote {path}" + (f": fill each ?, then `sim {a.design}`" if holes else f"; run it: `sim {a.design}`"))
        for c, l in zip(code, text.splitlines()):
            if "?" in c:
                # each hole named, with where its number comes from (block2#5)
                print(f"  fill: {c.strip():34} from the plan, the flags or the parts' datasheets"
                      + (f"; here: {l[len(c):].lstrip('# ').strip()}" if len(l) > len(c) else ""))
        for l in text.splitlines():
            if l.startswith(NO_MODEL):
                print("no model:" + l[len(NO_MODEL):])
        return 0
    ap = argparse.ArgumentParser(prog="sim", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design", help="the design folder or any of its files")
    ap.add_argument("--bench", help="the bench file (default docs/sim.txt)")
    ap.add_argument("--deck", action="store_true", help="write the deck and stop")
    ap.add_argument("--open", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-wait", action="store_true", help="exit 2, naming the two runs, when both ngspice slots are taken")
    a = ap.parse_args(argv)
    return run(Path(a.design), Path(a.bench) if a.bench else None, a.deck, a.open, wait=not a.no_wait)


if __name__ == "__main__":
    sys.exit(main())
