# sim

`sim DESIGN` runs a circuit file through ngspice and checks the
requirements its bench states, each as a range. A bench answers a
question nobody knows the answer to, and the plan asks it as a sentence
ending in `?`; `sim init DESIGN` drafts the bench for
that question off the circuit file, and drafts none when the plan asks
nothing. Most blocks have no bench. `sim DESIGN --open` opens the
netlist to poke at; `--deck` writes it and stops.
`sim help-bench` prints the bench file's statements.

## The bench

`docs/sim.txt` beside the circuit file. It says what drives the circuit
(`source VCC 12`; `source CC1 5 via 56k` for a host's pull-up), what
stands in for parts with no model (`load +5V 100`), what is set
(`set RV1 0.1`, `set JP1 open`), what to probe, and what to require:
`require freq(TRI) 4.0 5.0`, `require min(HYST) > 4.8`, `require i(R4)
2m 5m`. Measures are freq, vpp, max, min, mean and duty of a net, and
i, the current through a resistor of the circuit, taken over the
window (`window 1.5s 3s`, default the last half of the run). A source
is dc, `sin offset amplitude frequency`, or `pulse low high delay rise
fall width period` -- a CV step, a gate.

`ac 1 50k` in place of `tran` is a frequency sweep, 25 points a decade
unless said, about the operating point; `source SIG ac` is the swept
input at 1 V, and a `sin` source drives it by its offset and amplitude,
so a tran bench's input line serves both. Probes come back in dB
against that source; the measures are peak (the Hz of the largest
gain), f3 (where the gain first falls 3 dB under its start), gain (dB
at the start), max and min. A filter's cutoff, resonance and passband
gain are read this way, where a transient can only show the free
oscillation, which the signal level bends.

`thd(NET)` is the distortion at the `sin` source's frequency, in
percent, from ngspice's `fourier` over the run's last period; the deck
carries the matching `.four` so another simulator's log reads the same number. It
needs a `sin` source and a `tran`: an `ac` sweep has no waveform to
distort. It counts the 2nd to the 9th harmonic unless the bench says
`harmonics 20`.

A `tran` starts from zero, every capacitor empty. `tran 6ms 0.5us op`
starts from the operating point instead, every capacitor charged: a
tone through a coupling capacitor that takes seconds to settle is read
in a few periods. The tone still starts at the run's start, so a
high-pass of corner fc leaves an offset of fc/f of the amplitude that
dies at the corner's own rate; over one period it reads as distortion
of about fc/f times the period over the time constant (0.0004 % for 1
kHz through 10 uF into 10k). A tone that starts atan(fc/f) early has
nothing to settle: the operating point is taken with the source at its
first value, so the capacitor starts where the steady tone has it
(`source SIG sin 0 1 1000 0 0 -0.061` for a corner of 1.07 Hz: delay,
damping, then the phase in degrees). `options reltol=1e-6 abstol=1e-13
vntol=1e-10` is ngspice's `.options` as written: with those and a step
of a 2000th of the period, a figure of 0.001 % is the circuit's and not
the solver's. A figure under 1 % prints to three digits.

`noise 20 20k` in place of `tran` is the circuit's own noise at each
probed net over that band, 25 points a decade unless said, about the
operating point: the noise of every resistor and semiconductor, as
ngspice's noise analysis sums it. The report gives each probe's volts
rms over the band, the same A-weighted (IEC 61672), the density at the
band's ends and at 1 kHz, and a `from:` line of the parts the noise
comes from, each with its share of the power. With a `source NET ac`
in the bench it also gives the noise as it would be at that input, the
output's divided by the gain from it. The measures are noise, anoise
and inoise, in volts: `require anoise(OUT) < 30u`.

A model made of behavioural sources has no noise of its own, and the
total is then short by that part's. The report says so: a part
simulated by a model file that adds nothing at any probe, and a generic
op amp given no figures, each get a `quiet:` line. The generic op amp
takes its datasheet's: `model U1 opamp en=18n in=0.01p fc=100` is
18 nV/rtHz in series with the + input, 0.01 pA/rtHz at each input, and
a 1/f corner on en at 100 Hz. The figures are taken as the part's at
27 C; under a bench's `temp` they rise with the absolute temperature.

Every net and part the bench names is held against the circuit before
anything runs: a source on a net the circuit does not have, a `set` on
a part that is not a pot or a switch, an `i()` through something that
is not a resistor, each is a `FAIL bench:` line and the run does not
happen. A typo can no longer power the wrong node and pass.

`sim init` copies the bench off the circuit file for the plan's
questions: a `source` per power
net at the voltage its name says (+5V, +3V3; a VBUS is 5 V) and per `in`
flag, a `load` on a rail the circuit makes from another through a diode
(VBUS through a PTC and a Schottky to +5V), the source moved past a
two-pin part sim leaves out (the PTC), a `set` per pot and switch, the
nets the questions name probed (the flagged nets when they name none), a
`require` per output flag among them with the flag's caption
beside it (a caption that reads `2.4 to 3.3 V` becomes the two one-sided
requirements as written) and per range the plan gives a net ("+5V is
... 4.4 to 4.9 V"). Where only the design can say, the draft leaves a
`?` (a question that names no net gets `require mean(?) ? ?`), and the
bench refuses to load until it is filled. The numbers come
from the plan and the parts' datasheets, never from a run;
a bench whose ranges were tuned to the simulator's output proves
nothing.

A pasted block's benches answered their questions when the block was
made. `sch paste` and `sim init` carry them to `docs/answered/COPY-sim*.txt`
under the design's refs and nets, each headed by the block's result from
its own report: records, not runs. `sim DESIGN --bench docs/answered/...`
runs one if a question of the design's reaches it.

## Models

A part's kind is read off the filed part: JLC's category first
(`Operational Amplifier`, `Schottky Barrier Diodes`, `MOSFETs`...), the
description and part number for polarity, the refdes prefix last. The
report says how each was decided.

A part with a filed model is simulated with it, whole:

    $PARTS_REPO/parts/<PART>/spice/
        model.lib      the vendor's .subckt or .model, as ngspice reads it
        pins.md        the symbol pin on each of the model's nodes, one per
                       line in node order (`inp 3`; `unit 2` starts a second
                       unit of one package, supply pins repeated)

The model is copied beside the netlist and `.include`d, so any simulator sees
it too. Without one, a generic model stands in and the report names it
as a guess: the op amp is a behavioural block (open-loop gain with one
pole at its gain-bandwidth, output clamped 1.5 V inside each rail; no
slew, no phase inversion outside the common-mode range, no offset), the
diodes and BJTs carry textbook parameters, the MOSFET is a square-law
device with a 1.8 V threshold, a zener breaks down at the voltage in
its part number, an LED is red, green, yellow, blue or white by the
colour word in its label, else by its part number's suffix, else red
and said to be guessed. A part with neither, an MCU or an ESD clamp, is
left out of the deck and named. Connectors are open ends; a source on
a net is the bench's way of plugging something in. `model U1 opamp
gbw=1meg` in the bench puts a generic model over a filed one; `U1` names
the package when the circuit has U1A..U1D. For families sim knows it reads
rail-to-rail and gain-bandwidth off the part number (an MCP6004 is 1 MHz),
and the guess line says so.

`model U3 lib ../standins/TPA6132A2` in the bench simulates U3 with a
model kept with the design: a folder holding `spice/model.lib` and
`spice/pins.md`, the two files a filed part has, named from the bench's
own folder. It is for a stand-in written from a datasheet for one
question, which is not the vendor's model and is not filed as one; the
report's `model:` line says it came from the bench.

`subckt ../harness.cable.lib NAME +5V TX - GND` in the bench puts a
network kept in a file between nets of the circuit: a SPICE library
named from the bench's folder, the `.subckt` in it, then one net for
each of its pins in the subckt's own order, `-` for a pin left open.
It is how the wires between two boards (`sim cable --spice` writes the
library) or a board's copper join a bench. The pin count is held
against the file before anything runs, and a noise bench's `from:` line
names the network's own resistors under the subckt's name.

A pot is two resistors either side of the wiper, pin 2, with pins 1
and 3 at the ends; `set RV1 f` puts the wiper at f of the track from
pin 1. A jumper or switch is 1 mΩ closed, 1 GΩ open, between the nets
on its pins (a tactile switch's paired pins share a net; a two-pin
header whose refdes is JP is a jumper). `set C7 4.5u` is a resistor,
capacitor or inductor at that value in place of the part's own, for
what the part is under the bench's conditions: a ceramic under its
bias, the end of a tolerance. The report names each part set.

## What it proves

That the argument in circuit.md holds in a model of the parts that are
on the board: the filed model where there is one, a generic one where
there is not. A part's value is the filed part's, so the deck is the
design as ordered; a part meant to be fitted by hand from elsewhere
is not on the bench until it is a filed part.
It does not prove what a generic model leaves out (the
TL072's phase inversion: the requirement on the summing node's range
is that check, and it is the designer's number). The report lists
what was filed, what was guessed and what was left out above the
measurements so the reader can weigh it.

## Files

`build/sim/NAME.cir` is the netlist: the circuit, the bench's sources
and loads, the models. It is plain SPICE with no ngspice control
lines, so another simulator opens and runs it as it is (File > Open, Simulate >
Run, then pick traces); `--open` does that. `run.cir` is ngspice's
side, an `.include` of the netlist and the lines that write `out.txt`
with every probed vector by name (a noise bench writes
`noise_NET.txt` for each probed net instead: the density at the net,
at the input, and of every device). `ngspice.log`, `report.txt`. The
report's last line is `DONE` or `NOT DONE: n failed`; `sch status`
shows a sim stage when the plan asks a question (and in a library block
whose bench exists), current when the report saw the circuit's netlist
and is newer than the bench. A design whose plan asks nothing has no
sim row, whatever sits in docs/.

Those are docs/sim.txt's files. Any other bench writes the same set
into `build/sim/STEM/` (`docs/sim-osc.txt` into `build/sim/osc/`), so
two benches of one design run at once; `sch status` names each
bench's own report in the sim row. docs/sim.txt, the question's bench,
is the one that gates; another bench is asked for only when it ran and
failed, and one naming nets the circuit lacks (a block's bench left in
docs/) is pointed to docs/answered/. In a library block those folders are ignored, and the main
bench's files print paths from the block's folder, so a re-run from
anywhere leaves git clean when nothing changed.

## Needs

ngspice (apt `ngspice`, or the build `cloud/bootstrap.sh` unpacks from `vendor/ngspice`) and `sch` for
the circuit file and the parts library.
