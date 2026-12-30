---
name: board-review
description: Review a board netlist for connection and value defects — an output that swings past another pin's absolute maximum, a wrong component value in a block. Activate on "review this board", "check this netlist", "check the pins", "look at this schematic", before a first power-up, or whenever a .NET netlist is handed over. Drives the `parts` and `netlist-resolve` tools and runs one agent per net.
---

# board-review

A netlist review that catches what a section-by-section review misses. A 12 V
push-pull gate-driver output on the same net as a comparator input rated 3.6 V
reads as a correct connection in the power stage and a correct connection in
the analog stage; it is a defect only when "what does this output do" and "what
can that input survive" are joined on the one net.

**Agents reason. Scripts fetch, join and account. Nothing scripted renders a
verdict.**

## Tools

    parts                       read the datasheet pin cache
    parts --missing <netlist>   which parts this board needs and lacks
    parts --check               which cached entries are incomplete
    netlist-resolve <netlist>   netlist + cache -> one JSON bundle per net

Run `tools parts` or `tools netlist-resolve` for full help. Both run on their
own, with no agent in the room, and every step below stays that way.

## Pass 0 — fill the cache

    parts --missing <netlist>

One agent per missing part, in parallel. Each one:

1. Find the datasheet on this machine: the parts library's own
   `datasheet.pdf` for the part, then the design's folder, then any
   datasheet folder beside the library. Nothing is downloaded here; a part
   with no datasheet on disk is reported, not guessed at.
2. It belongs at `$PARTS_REPO/parts/<PART>/datasheet.pdf`, the part number with
   slashes and spaces turned into underscores.
3. Read the pin configuration table **and** the absolute maximum ratings
   table. Both. The defect this tool exists for needed both and lives in
   neither alone.
4. Write `pins.md` in the format the parts library's README gives, with a
   section and page citation on every row.

**Read the pinout for this package.** Different packages of the same
part renumber pins — the INA381 DGS and DSG packages disagree — and a wrong
entry becomes a confident fact that propagates into every future board.

Then `parts --check` until it is clean.

## Pass 1 — one agent per net

    netlist-resolve <netlist>

Writes `board-review/nets/<net>.json` beside the netlist plus
`coverage.json`. Skip bundles with `"rail": true`.

**One agent per net. Not per subsection.** A defect between two pins in
different subsections lands on any partition's seam. A net has no seam. If the
net count makes one-agent-per-net impractical, say so and ask: batching nets
together is where the defect hides.

Each agent gets one bundle and answers: **can every pin on this net coexist?**
The two fields that decide it are `swing_resolved` on outputs and
`limit_resolved` on inputs.

A bundle with a non-empty `unresolved` still goes to an agent, flagged, so it
knows its view is partial rather than assuming completeness.

Defects:
- an output whose swing exceeds another pin's limit
- two push-pull outputs on one net
- nothing driving a net that has only inputs, with no pull
- an analog input sharing a net with a switching digital output
- drive strength inadequate for the load

**Not defects:**
- an open-drain output (`logic_od`) with a pull-up
- a divider tap whose downstream node is within limits
- a pin marked 5 V tolerant on a 5 V net
- a passive network between two otherwise incompatible pins

**False positives are a failing grade, not a nuisance.** A real board is mostly
correct nets: a dozen identical DAC ladder nets that are all fine.
A tool that finds the true defect by flagging everything has found nothing,
because nobody reads the ninth report.

**A finding without a citation is discarded, not downgraded.** Every finding
names the datasheet fact it rests on.

## Pass 2 — one agent per subsection

Catches what per-net cannot: wrong component values, missing parts, topology
that doesn't work. A 120 µF flying capacitor in a charge pump is a correct
connection and a wrong component; no per-net view will ever see it.

Subsections come from `sections.txt` beside the netlist:

    power_24v   U7 Q2 Q5 C26 D5 C24 1
    spike       U4 Q1 C19 R11 R12 R13
    dac         U2_SW1 U2_SW2 U2_SW3 U2_SW4 R3 R4 R5 R6 R7 R8

If absent, propose a partition from connectivity and have it confirmed
before running.

## Severity

| `destroys` | will damage a part |
| `wrong` | works, does the wrong thing |
| `suspect` | probably wrong, needs a human |
| `note` | worth knowing, not a defect |

Any `destroys` finding is **re-derived from the PDF in this run**, not taken
from the cache. Cheap insurance on exactly the findings that get acted on.

## Report

Markdown. Each finding: net or section, severity, a
one-sentence claim, the two conflicting facts each with citation, and what to
check on the schematic.

Print the coverage numbers every time, including when nothing was found, so
"no findings" and "checked nothing" read differently.

