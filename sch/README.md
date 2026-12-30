# sch

Draw a schematic from a circuit file, then change it by command.
Designs are KiCad (`--for kicad`). Lives
in `~/tools/sch`, shim `~/tools/bin/sch`, registered in `~/tools/manifest`.
`sch --help` for verbs (`--for` names the EDA, no default), `sch help-format`
for the circuit file, `sch edit --help` for the edit commands. This file
is what holds now.

Depends on `lcsc2kicad` (`~/tools/packages/lcsc2kicad`: the KiCad writer and the part
record, part.json's models) and pydantic, and runs in tools' own venv, which
`~/tools/bin/setup-python` builds and checks. The parts library is a view of cloud-parts
(`parts library import $CLOUD_PARTS --into VIEW`, then `PARTS_REPO=VIEW`); nothing is
filed or fetched (`SCH_NO_FETCH=1`). The `[ci]` extra in `pyproject.toml` builds an empty venv
from git. The suites are not in this export: they run where it is built.

Pipeline: circuit.txt -> symbols from the parts library (`$PARTS_REPO/parts`,
a cloud-parts view; a part is named by its MPN, `parts find` or `cloud-parts find` finds
one, sch never fetches) -> place (`pinblocks.py`; `place.py` for a block with
op-amp units) -> route (`route.py`) -> write
`NAME.kicad_sch` (`kicad_out.py`) -> read the
written file back (`kicad_in.py`; `check.py` checks the
scene) -> render SVG, tiles, report, score. The
report is the acceptance test: nets match, wire ends on pins, nothing
overlaps, every guess listed. `layout.json` is the drawing in sch's own
frame; the sheet file is it written for the EDA.

## The design folder

    NAME.pdf, NAME-bom.xlsx     printed sheet (from the tool's own SVG), the BOM (build writes both): a dnp
                                part is off the BOM sheet JLC reads, on a "Not fitted" sheet at quantity 0
    docs/NAME.txt               the circuit, with sim.txt, circuit.md, pins.md, the rest of the writing
    kicad/                      NAME.kicad_sch, NAME.kicad_pcb, the project, lib tables, PARTS library
    build/sch/                  layout.json review.txt review-rounds.json friction.log
                                report.txt NAME.svg tiles/ stale/
    build/pcb/                  blocks.json frame.json tiles/ before-copies
    build/stale/                what `sch tidy` moved out of the root that no target owns

A design keeps its files in folders by what made them. KiCad is the
target: `--for` is still required on a build, and everything that picks
a target without being told picks KiCad. `sch tidy DESIGN` gives a folder this shape and prints each
move; `sch status` lists a file still at the root as an open item.

Every verb takes any of the design's files or the folder (`project.py`).
`~/tools/designs` lists the designs, `name | folder`, like `manifest`.

    sch status DESIGN [--json]   the gate per tile, then the stages (circuit, sheet, review,
                                 board, routed, outputs), what is open with its remedy, the
                                 next command; --json is the object a page reads
    sch status --all             every design in ~/tools/designs, one line each

Status is read from the files every time (`status.py`), never from a
written ledger. Open items: a FAIL line, an unanswered tile, a sheet
saved in the editor after the build, a board seeded from an older sheet.

## The loop

1. Design before drawing: topology chosen, envelopes in `pins.md`,
   values argued in `circuit.md`, one `plan` paragraph in the circuit
   file (build refuses a circuit without one). A block that came from
   a head rather than a datasheet or a reference drawing says so.
2. `sch build docs/NAME.txt --for kicad`. Exit 1 on any
   FAIL. The sheet is staged in `build/sch/`.
3. The look. Every tile, two questions: is this beautiful, what would
   you move first. `sch review DESIGN --from FILE` files the look on
   `sch review`'s packet (pictures and the rules) and files its answer
   in `build/sch/review.txt`.
4. `sch edit` what the look found; build; look once more at what
   changed. Build before the final look: an answer binds to the tile
   the build wrote.
5. The gate passes: the sheet is copied into its target's folder, the
   PDF and BOM to the root. `pcb seed` takes it from there.

### The gate

Nothing sch draws reaches the design folder until it has been looked at.
`build` and `edit` promote the sheet only when the report has no FAIL
and `review.txt` has, for every tile, both answers written against the
tile's current hash, `beautiful: yes`, `move first: nothing…`, and one of
the tile's parts named; a closed move under `beautiful: no` leaves the tile
open, and a question in `move first` is not a move (the second ask comes once,
then files the tile open as a stall). Otherwise the sheet stays staged, the last promoted sheet stays
where it is (status says the staged build is newer), every render
wears a red banner, and the last line is `NOT DONE: reasons` with `next:` above it, the command `sch status` would name. `sch add` and `pcb seed` refuse on the
same list (`review.gate`). There is no flag that skips it:, seven
blocks were handed over with every answer blank, the reminder filtered
out of the builder's own terminal.

A changed tile keeps its answers marked `(stale: HASH)`, so a handful of
moves needs one look at the end. `review-rounds.json` counts rewrites
and keeps every answer, in order, with the hash it answered; at round
three the packet says defend it or give the one move.

### The look

`sch review DESIGN [TILE ...]` prints one PNG per open tile with its round
and, under it, `precedent NAME (REFS): PNG` for each signed sheet in
examples/pin-shapes its parts are read to (the drafter reads each once and holds
those parts to it), and nothing else: no netlist, no report. The packet
carries the rules (pin-blocks.md's Every block, each precedent's rule) and
the builder's `--fact` lines, never a verdict. A fact phrased as a verdict
-- "the resistor sits where `where` ranked best, defend it" -- gets a row of
wrongly drawn parts approved in one answer. The netlist is the machine's (`check.compare_nets`); the look is
the eyes'. A reviewer that suspects a mis-wire writes one `defect:` line and
the builder runs `sch trace`. The reviewer is `sch/reviewers/drafter.md`,
run headless by the look: Read only, one Read per
tile, moves name parts and never nets. The Agent tool no longer offers it,
so no builder writes its brief.

`sch add DESIGN.txt R16 0603WAF1002T5E --net AUX_L=1 --net GND=2` is the incremental
plan's add, on the pair: the part line into the circuit file after the last
part of its block, its pins onto the net lines, its ref onto the block line,
comments kept; a placement chosen by `where` on the map the drawing already
makes, around the pin it shares its first signal net with (`--near
REF[.PIN]`, `--at X Y` override); its pins routed with every other wire
kept; layout.json saved; then the build, which replays a pulled drawing with
that one change. A ref already there, a pin already on a net, or no spot
that routes is a refusal and the circuit file is put back
(`build/sch/NAME.before-add.txt` is the copy). The sheet-level `sch add
FILE.kicad_sch PART` stays for a drawing sch never made. `sch rebuild
--block NAME` redraws one block on the pair; `sch remove` is the sheet verb.

`sch fix FILE.kicad_sch --parts [CIRCUIT]`: every symbol on a
KiCad sheet takes the identity its circuit line names, the filed part's
own library symbol as its lib id, into lib_symbols and the library
beside the sheet, its footprint, value, LCSC and MPN. Position, turn,
wires and uuids stay. A swap whose new symbol puts the pins elsewhere,
or whose footprint would change, is refused by name, since the wires
would come off. A stale lib id under edited fields is an out-of-sync
that is never allowed, so there is no field-edit path.

`sch review DESIGN --from FILE` files the drafter's report itself, rather
than having its answers retyped. The packet prints
each tile as `tile NAME HASH` and the drafter copies that line; an
entry whose hash is not the tile's now is refused with "this tile
changed, look again", one with no hash is refused too, and `defect:`
lines are handed back for `sch trace`, never filed. A refused `sch
edit` names the rule each part it touched is drawn by and the exemplar
sheet of it: `R14 is a hang-to-rail from U1.3, see
examples/pin-shapes/hang-to-rail.txt`. And the circuit file can name the precedent itself with a
`draw` line (docs/vocabulary.md).

The picture to judge is a window at a scale where the grid is visible,
never the whole sheet (`sch look`). A drawing that misleads an agent
misleads a person: a misreading is a finding. A blue dot marks every
point where three or more wire arms of one net meet, so a node and a
crossing stop looking alike (`render.junctions`).

    sch look DESIGN PROG | U1 --px 14 | 20,-40,60,30    a block, a part, a window; PNG
    sch render FILE.kicad_sch [-o SVG]                  what is in the file
    rsvg-convert -w 2600 x.svg -o x.png                 never qlmanage: it crops a wide sheet

The drafter test, per tile: a flag pair that could have been a wire (a
feedback loop, a pot's ends, a cap on the next pin: lift the symbol,
move the part, wire again); a wire that snakes where one L would do
(move the part it serves); a power symbol boxed in by a cap bank
(move the bank, not the symbol); a power net drawn as a box instead
of its symbol (a defect: the engine forbids it, so a box means a
reader or writer is wrong); anything in the spare row; labels on
wires, pins, or each other; would you move fewer than ten things.

The yuck test: a yuck while looking says zoom out; a fix that yields
new yucks says back up; one fix that makes two yucks is toast. Anything
that feels wrong wants a different rule or fewer rules, almost never
more. A rule with "unless" in it is policy, not a machine. A rule that
undoes work the tools did themselves is broken by default: find the cause
upstream. Measure, don't fit: every format fact here came from a
probe file or a re-save.

## Verbs

Every verb that changes a drawing ends with `next:` and its verdict, and a
refusal ends with the verb that would work, then the override. A new verb
keeps both: mid-task an agent reads the last lines of the output, and a
verb this section names is easy to spend an hour going past.

In Claude Code the same verbs also run through the `sch` MCP server
(`sch/mcp_server.py`, registered user scope). Its `sch` tool takes the
command line after `sch` and returns the output, then each tile the call
changed as a picture, at most four; `--rewire` and `--fresh` send none.
`sch_look` returns one window. Its `pcb` tool runs pcb verbs the same way and returns a window
around each part a call moved, or the whole board when it changed copper
and moved no part. On a tile path printed by every build
was read past for an afternoon; a picture in the result is part of the
answer.

Drawing and asking:

    sch build CIRCUIT --for EDA [--keep L.json | --rewire | --fresh] [--why R5,C11] [--force]
    sch edit DESIGN "rot C2 270; move C2 to -2.54 -25.4; put R2 -2.54 -38.1 90; map U1 8; why U1.8"
    sch edit DESIGN --dry ...          everything an edit does, into a folder then thrown away
    sch pack DESIGN [--figures] [--dry]  the blocks set out again in the circuit file's order on the smallest
                                       landscape page, glued and centred, each moved whole (pin-blocks.md, The page);
                                       --figures also sets a block's loose figures out again inside it
    sch where DESIGN C1 [--near U1.2 | --at X Y] [--map]   every spot C1 fits and routes, ranked
    sch trace FILE.kicad_sch [NET ...] each net's drawn path as text, from the file
    sch check FILE.kicad_sch [CIRCUIT] nets, wire ends, overlaps, rails, ports, flags, vocabulary
    sch pins DESIGN                    the MCU's signal pins on the placed board: side, target, turn, crossings,
                                       and whether each pin gives what its net needs (`needs` lines, ST's pin table)
    sch pins DESIGN --search           moves inside the needs lines that cut the crossings; writes nothing
    sch pins DESIGN --apply            the search's moves into the circuit file's net lines; rebuild, look, pcb update after
    sch rename DESIGN OLD NEW          one net's name in the circuit file, the sheet's labels and the layout
    sch edit DESIGN "tap U1.14 1.5 -2 stand"   a flag on a stub off a pin's drawn run, for a hand sheet that lacks its terminal

A build keeps each wire whose two ends still hold and routes only the rest
(`--keep` is the default when a layout exists). So a router change tested on a
drawing with kept wires tests nothing: nothing moves until `--rewire` or
`--fresh`, and a replay of a pulled sheet keeps its ports too. `edit` checks each command against the claims map before it
takes; a refusal names the claim ("no — lane U1.2, owner C3") and the `where --at`
that finds the closest spot. `put` is move and rotate as one checked change.
`--shove` pushes what is in the way along its row, up to eight grids, two deep, all
or nothing; lanes, loop paths and pinned ports refuse. `move R7,R8,J1 10 0` moves a
rigid group. After the commands every port and wire is thrown away and the router
runs again, so the outputs are always a routed drawing. `map` prints the claims as
one character per cell; `why REF.PIN` says what refused each port spot. `port
REF.PIN DX DY` pins a port through re-routing; `unport` hands it back.

`where` routes the nearest 60 fitting spots and ranks them: shorts
first -- `short` counts the netlist findings a spot adds, from the
readers' connectivity run on the layout split into segments the way
KiCad writes it, so an idle vertex landing on another net's run is a
short and not a crossing -- then bare pins, then the part's signal
pins flagged instead of wired, then wire segments on its nets, then
distance; the best row is a `put` to paste. `where` ranks parts only;
nothing ranks a port's spot.

A `draw:` line per passive is the placer's reading, before any of it is
drawn: the template (docs/pin-blocks.md), the anchor pin it serves, and
the series parts between (`draw: R14 hang-to-rail from J7.4 via R13`).
`from no pin` is the line to answer: nothing that block anchors reaches
the part, so it lands in the spare row -- move it to the block whose pin
it hangs from (the VBUS divider), or name the pin.

The score line ends every report: `flags` (net-flag ends on signal
nets: wires that could not be drawn), `snakes` (more than two bends),
`crossings` (between nets), `wire` in grids, `sheet` extent. None fails
a build. Flags tracked a person's judgment on the first LFO.

The sheet and the circuit file both hold the netlist and both get
edited (`sync.py`); the tool keeps them agreeing:

    sch compare A.kicad_sch B.kicad_sch  pins, ports, wires and nets that differ; empty for the same drawing
    sch pull FILE.kicad_sch            the sheet's parts, nets, placements, ports and wires back;
                                       a circuit line that still matches is left as written
    sch build ...                      refuses a sheet saved in the editor since the last build or
                                       pull (pull first, or --force)
    sch add FILE.kicad_sch PART [--at X Y]   a library part on the sheet, wired to nothing
    sch adopt ROOT.kicad_sch [--name N]  a KiCad sheet or project sch never built becomes a design in place:
                                       docs/N.txt from what the sheets draw (one block per page unless the
                                       symbols say otherwise, `page` lines), layout.json seeded with a frame
                                       per page at the sheet's own coordinates, pulled twice
    sch edit FILE.kicad_sch "move R1 2 0"   on a sheet sch never built: a part by grids, dragging the rails,
                                       labels and leaf parts on its pins; a wire into anything else stretches
    sch connector FILE.kicad_sch J2 [--down|--right] [--at X Y] [--from OLD,..] SPEC...
                                       a connector's pins redrawn: a rail on an end pin, GND (a drop, or a
                                       shared bus when the pins point sideways), a label per signal
    sch fix FILE.kicad_sch --rails [--text REF,..]   every rail upright whichever way its library drew it;
                                       a part's reference and value beside its body, level
    sch look FILE.kicad_sch REF|X,Y,W,H   a window through kicad-cli's SVG; sch review FILE.kicad_sch NAME=X,Y,W,H ...
                                       the drafter packet for windows, --from files its report (kicad_edit.py)
    sch remove FILE.kicad_sch REF ...  parts off a KiCad sheet with the wire segments on their pins;
                                       nothing else moves, and each end left reaching nothing is named
    sch fix FILE.kicad_sch --parts [CIRCUIT]   every part takes the number and value its circuit line names
    sch bom SHEET [-o NAME.csv]        from the saved .kicad_sch, never the circuit file
    sch symbol | footprint PART.json   draw a filed part (parts render calls these)

`synced` in `layout.json` is a hash of each file, written by every
build, pull, add and fix; `pull` refuses when both changed since they
last agreed (`--force`: the sheet wins).

`drawn` in `layout.json` says who drew each block (and each part in no
block): `by` (pin-blocks, orbit, pull, paste:LIBRARY-BLOCK, edit, add,
kept), `how` (build, fresh, rebuild, pull, paste), `when`, `sch` (the
commit that ran, or "working tree") and `moves` (edit and gather
commands on its parts since). A plain build leaves a kept
block's record alone; `--fresh` and `rebuild --block` write new ones; a
pull marks the blocks whose parts the person moved; replay, tidy and
rename carry the records. A block drawn before records is backfilled
`how: kept` with no time. `sch status` prints one line per block, and
report.txt's first `placer:` line names the placer that ran.

The part number is what gets ordered. A passive whose value is a
quantity the filed part is not (`part R4 0603WAF1001T5E 100k`,
0603WAF1001T5E being the 1 kΩ) is `FAIL parts`; the sheet is drawn and the gate holds the BOM
and PDF. An IC's or connector's value is a label and is never checked.

## Who looked

`review.txt` carries the drafter's answers and a `looked by` line saying
who looked. The gate exists for one purpose, that somebody actually
looked, and without a name on the answer nothing in the record separates
a drafter's look from a builder writing its own pass. An answer from
before the line existed is stamped `unrecorded` rather than left blank,
so the file says what it does not know instead of reading as signed.

## Rules the engine enforces

The drawing rules every tile is held to are pin-blocks.md's Every block;
the drafter's first look (`sch review`'s packet) is the pictures and one
question, not the rules; the look holds a `no` against them once
before filing it. Where a paragraph here
says otherwise (ground a symbol per pin, decoupling on the rail's bus
column) it is the orbit placer's rule, retired, not pin-blocks'.

Space (`claims.py`): the sheet is a grid of 1.27 mm cells. Each body
outline, pin, text and port claims cells; nothing claims a claimed
cell. Wires are A*-routed through unclaimed cells; two nets cross only
at right angles. Pin tip cells stay open and a wire may only end on
one; wires of another net keep one cell off any tip. Every connected
IC or connector pin owns a lane outward before any passive is placed.
Ports are placed after all parts. `check.invariant` re-derives the
same rects from the written file (`claims:` lines). What the router
cannot reach within 44 cells becomes a named port. One wire budget
(`REACH`, `MAX_LEN`, `MAX_STRAIGHT`, `SEARCH_LIMIT`, `wire_ok`) serves
placer and router alike.

Deciding: `sch build` exits 1 on a bare pin, a spare-row part (a
block's spare row included: `blocks.build` carries it; it was
dropped and a spared part built DONE), a split net, a wire end off its pin, a claims violation. `layout.bare` and
`layout.spare` are what the search scores and the build fails on;
warnings are for a person and nothing decides on their text. One
search (`cli.search`) tries room by placement order and scores after
routing; the placer never grades itself. A part's kind is settled once
in `circuit.load` (`kind=`, else the refdes prefix; Y1, Q1, RN1 are
refused without one). `route._signal` is a union-find over the net's
pins with one sweep at the end: every component is the whole net or
has a port. A net with one pin leaves the sheet and gets a flag. Every
ordering is a total order on (kind, ref, pin).

Placing,: `sch build` draws with pin-blocks (`sch/pinblocks.py`,
`docs/pin-blocks.md`, Every block) -- per side of a chip the ground bus first, rail
buses up to a symbol above the top pin row, a declared bypass cap in its own column
off its pins, hangs and series parts in slots out, one flag column, the awkward part
past everything; only a bulk cap in the row above the chip; each chip and connector
its own block, arranged near each other. Pin blocks draws sides: a connector whose
connected pins all leave one end (a top-entry XH) is turned a quarter onto a side
first, the turn that stands its rail pins over its ground pins. A chip's end pins
still continue a chain straight out (a FET's drain), and a series or hang part off
the end pin of a pot or a transistor still lands in the spare row -- which now fails
the build. The numbers are read off the reference stepper sheet. An op amp's
feedback network is drawn on its rows over the unit (pin-blocks.md, The op amp's
feedback row).

The orbit placer that drew before pin blocks is gone; the paragraphs below are
its rules, kept because `check` and the readers still enforce the parts of them
that are about the drawing rather than the placing.

Ports: a port's kind is its net's (`place.port_kind`): on a power net
a ground symbol or a rail bar, on a signal net a flag. Nothing else
can be constructed, `check` FAILs a sheet that draws a power net as a
box (`boxed_rails`, both readers), and both writers refuse one: a boxed
GND or +5V three grids out from every IC and connector power pin is not
a drawing anyone reads. A power symbol stands its way up, VCC bar
up, ground down; a part between two rails stands the higher rail up,
and a net feeding an IC supply pin outranks a declared reference.
Ground is a symbol per pin: a chip's sideways ground pin stands its
symbol three out and two down, stacked siblings in one row, columns
two apart by rank so the drops nest; a symbol first at every spot the
candidates offer, a join onto a sibling's ground wire only when none
fits (`joins` on the score line counts a symbol shared between parts;
a chip's pins on their own bus cost nothing), else the
build fails naming the pin. A rail is one symbol per part, three out
and two up, the bus its sibling pins and the decoupling cap join. Net
ports are plain boxes, wide enough for the name, never rotated: four
drawings of a horizontal box with the pin arriving from a different
side (`ports.py`). A port is part of its part: every connected IC pin
owns a lane three grids long plus its name box, a flag stands at
exactly three grids, a passive's symbol one grid past its pin. A pin
farther than `REACH` from every other pin of its net claims its flag
and stub before any signal wire is routed.

The placement vocabulary (`check.vocabulary`, docs/vocabulary.md): five
rules the placer applies with no line in the circuit file, each written
as a predicate over a drawing. `face` -- a passive's rail pin points at
its rail, up to a supply and down to ground. A part between two rails
is one finding, never one per pin: two lines that cannot both be
satisfied are the predicate reporting on itself. Ground settles it
whatever it sits under; two supplies do not, since the ranking reads
pin names and cannot see that VBUS through a Schottky is the higher of
VBUS and +5V, so there the part is asked to stand and a `face` line
says which way. `drops` -- sibling power pins leaving one
side stand their symbols in one row, columns two apart by rank, so the
drops nest and never cross; two pins that reach one symbol have joined
onto one run, which the score counts and this does not judge. `rail` --
one bar per part and net.
`room` -- the three grids in front of a connected IC or connector pin
are the pin's. `clear` -- a grid of wire between any two pins, two at a
junction. And `template` holds a drawing to its own reading: a part read
series-then-flag, or series-between on either anchor, lies on its anchor
pin's axis past the tip; read per block (`templates.survey_by_block`),
split parts and parts reached `via` another skipped, the other templates
left until their signed sheets say what axis means. Geometry comes off the sheet, a pin's net from the circuit by
(ref, pin); `sch check` and the build report them as findings, never as
FAILs, until one is silent on the reference sheets and the placer
asserts it.

Placement (from a hand-drawn 556 block):

- Ground-bound parts stand in a row under the IC, GND port under each,
  columns by pin rank so the drops nest and never cross; VCC-bound
  parts mirror this above, two columns out so the bus column stays
  free. An IC power pin's port is 3 grids out and 2 up (down); sibling
  pins on that side join the wire. Sibling power pins share one bus.
- Decoupling is explicit: the cap on the bus column at the IC's VCC
  pin, ground its own symbol. No cap banks except on a big MCU. The
  operative half of that is the rail's own clause — *the bus its sibling
  pins and the decoupling cap join* — and not the column: a free column
  buys nothing on its own, and `where` already offers the cap a spot one
  grid out when the supply pin has a side to itself.
  What a column cannot do is keep the join. A gather that re-places a
  cap can leave every pin on the rail carrying its own bar, spending
  joins the router had already made. `check.one_rail_symbol` reports the
  part left holding two, and `sch gather` refuses a move that would draw
  more rail symbols than the drawing has (`--force` writes it anyway).
  `joins` on the score line is not that guard: it counts GROUND pins
  that did not get a symbol of their own, by design, because a rail's
  sibling pins joining its bus is the convention rather than a defect,
  so it reads 0 whether the bars went from three to five or not.
  The two guards watch opposite directions on purpose: the rail guard
  counts vcc and is blind to grounds, `joins` filters to ground and is
  blind to rails. Ground is a symbol per pin and a rail is one symbol
  per part, so one movement is a defect in one and the convention in the
  other, and neither guard can stand in for the other. Counting every
  power symbol instead would refuse a gather that takes `joins` from 2
  to 0 by giving two ground pins symbols of their own.
  A gather can spend four things without saying so, and three are
  refused: the netlist, a rail bar, a ground symbol, and a drafter's
  answer — the last goes stale on its own when the tile hash changes.
  A gather that buys thirty grids of wire for a ground symbol, two flags
  and eleven grids is refused and reported rather than forbidden, and
  `--force` is for whoever decides the trade.
- Series parts lie inline on the pin row past every drop column; on a
  passive node line the taps come first, on 2-grid stubs, the series
  part after them. Two adjacent same-net pins join by a U half a grid
  out. A pot stands above its line.
- A divider (one resistor to a higher rail, one to ground, from
  topology alone) stands in one column, rail - R - node - R - rail.
- Feedback: a two-pin part whose ends sit on two sideways pins of one
  unit, one alone on its side, lies outside the unit parallel to that
  edge, over the top when the input is in the upper half; its two
  L-paths are reserved (`Claims.loops`). A part-less loop (a unity
  buffer) gets its path reserved as soon as the ICs stand and the
  router prices it at half. Dual op amps stack six grids apart.
- A slot the anchor pin cannot reach along the row and one drop is not
  a slot. Wires up to 80 cells are fine when nearly straight; a snake
  longer than 44 becomes a port pair. A two-pin part's labels sit
  beside it when its pins point up and down, above and below otherwise.
- Every placed part is aligned so its first pin tip is on a cell.

Labels and ports (modelled on KiCad's): a signal net's flag is a
**label**, text sitting on the wire at its end, 1.27 high, lifted 0.35
above the line, running away from the wire (along it, beside it, on a
vertical wire); no box, no pin. A **port** is a body at a free wire
end pointing away from the wire: a block's terminal, a KiCad global
label. `place.port_kind` decides: a power net its symbol, a terminal a
port, any other signal net a label; with `place.FLAG_KIND` at `net`, the
build's setting, every flag is drawn as its box. The KiCad reader gives a local
label kind `label` and a global or hierarchical one `net`, with the
extents `scene.port_item` draws, so the checker judges a KiCad sheet
by KiCad's shapes. A port written on a junction or mid-wire gets a
two-grid stub out the free side first (`kicad_out._port_anchor`).

Terminals: `flag VIN in "2.2 to 5.5 V"` names a net as a terminal of
its block (`in`, `out`, `inout`, or nothing; the caption is for the
card). The net gets a flag at the block's boundary even when it never
leaves the block, so a library block drawn alone still shows where it
connects; in KiCad the flag is a global label with the direction's
shape, and the pull reads it back as a flag. A `flag`, `plan`, title
or comment edit leaves `circuit.netlist_sha` alone: the netlist is
parts, nets, power and blocks, and a pulled drawing replays after it.

Blocks: `block POWER U2 D1 D2 C7 C8 C9` in the circuit file. Each block
is placed and routed alone, a flag on every pin where a net leaves,
blocks packed in shelves, `move POWER 10 0` moves one. Inside a block,
wires; between blocks, flags. A part in no block is a block of its own.
One connector per block; a big IC's orbiters are their own blocks. A
flag at a block boundary is joined by its block's pins; a flag from
`settle`'s retry or a person's `port` is an island. Tiles are one per
block; review those, not the sheet.

## Pages: a design drawn on several sheets

A KiCad project is a root of sheet symbols and a sub-sheet per symbol,
and the client boards came in that way, four to seven pages each. One
circuit file per page would say the power page is a design; it is not.
So a design has pages: `page NAME BLOCK ...` in the circuit file, a page
being a set of blocks (blocks already carry the tiles, the review and the
placement, so nothing the drafter loop does changes). `kicad_in.ProjectView`
reads a root and its sub-sheets as one: a net joins across pages by its
power symbol's value, by a global label's name, or through the root --
a page's hierarchical label is the root's sheet pin of that name, and the
net is whatever the root wires that pin to, named by the root's label when
it has one. A local label or an unlabelled net is the page's own, and gets
the page's name in front only when another page uses the same one.
`kicad_pull.pull(..., page=NAME)` keeps each page's placements, ports and
wires under its page and its frame in `kicad_frames[NAME]`. `sch adopt`
runs the whole thing on a project in place. Not yet: the writer, so
`sch build` refuses a design of pages and the pulled sheets stand as the
drawing; `sch look`, `sch edit` and `sch connector` work on them, and
`sch fix PAGE.kicad_sch --parts [--swap]` reads the design's circuit file
and touches the refs the page line puts on that page.

`--swap` on a KiCad sheet also replaces the drawn symbol with the
filed part's: the quarter turn that keeps each pin pointing as drawn and
moves the tips least, the body centred where the old pins were, a run to
one label or rail laid again as a stub, the rest stretched with a bend
where it must (kicad_edit.carry). Pins are matched by name -- JLC's
1N4148WS has 1 = K where the import's had 1 = A -- and the circuit file's net
lines are renumbered with the sheet. One part at a time under a netlist
guard: a short or a lost pin is refused and the next turn tried, a pin
that was on nothing joining its net is a repair. A part of more than four
part whose carry adds a crossing or a snake to the sheet's score is undone:
it keeps its drawing when its pins match by number, and is refused when the
filed part renumbers them (a diode's drawing left on a renumbered footprint
would be backwards on the board). `sch edit` on a raw sheet also takes
`label NAME DX DY [ANGLE]` and `prune`; `rail REF PIN` takes the pin number.
`sch fix PAGE.kicad_sch --nc` is the writer's no-connect rule on a raw
sheet: a mark on every pin the circuit file puts on no net. `sch rename
ROOT.kicad_sch OLD NEW [OLD NEW ...]` on a raw sheet or an adopted
design renames on every page, the root's sheet pins, rail values and the
circuit file's net, flag and power lines as one step, guarded by the pin
sets (the client nets to the diagram's words). `prune` also drops
a local label on nothing. A wire under a hierarchical or global label is
the page's pin on a net of the project and stays, however little else it
reaches; every edit, and `remove --prune`, is judged on the project's
netlist (kicad-cli on the root sheet), so a net split on another page
refuses it (LO_BEAM_EN off the client MCU page). The project reader joins a global or hierarchical
label by the net it sits on, not the net's chosen name: a local label on
the same wire had hidden the control board's RAW enables from the circuit file.

## Pluck: a block out of a sheet the tool never built

The pluck is a cut, not a redraw:

    sch pluck node board.kicad_sch J1 R1 R2 U2 D1 -o ~/tools/library/blocks/usb-c-esd-5v

A KiCad design that reached a board has geometry worth keeping, so
`kicad_cut` drops nodes and moves nothing. The group's symbols stay
where they were drawn, and a wire stays when its run reaches one of
their pins -- so the GND run that served the MCU goes and the GND run
under the connector stays. Labels, junctions and rail symbols left
standing on nothing go with it, the title block takes the block's
name, every kept part takes the block's own name in its `Block` field
-- they arrive wearing the blocks of the design they came out of, and
a pull reads those back and splits the library block in two -- and the
report names the terminals and every group pin now bare. Each terminal
the circuit file's `flag` lines name stops being a plain label and
becomes the port the tool draws: a global label wearing the flag's
direction as its shape and the caption as a hidden `Note`, which is
what `kicad_out` writes and what a pull reads back. A port is
justified left or right and nothing else: a label is justified bottom
as well, so its text sits above the point it marks, and a port that
keeps that has its whole tag body hung off the anchor — standing off
its own wire, overlapping the row below. A rail is never a port — it is
drawn as its symbol. Run it again after a caption changes
and the port that is there takes the new one.
The board is cut the same way: footprints byte for byte, and a track
when the flood from the group's pads reaches it and it is nearer those
pads than any others, which is where a rail run between two blocks is
cut. Zones, board graphics and groups do not travel. If any kept track
ends on a pad the board gives to another net the whole copper is
refused, named -- a block places the footprints and routes nothing
rather than carry a bad round trip.

A pad turns by MINUS its footprint's angle. KiCad's Y is down and its
angle is counterclockwise on the screen, so the plain rotation matrix
mirrors every multi-row package about its own centre line and leaves
two-pad passives looking right. Measured on node board: the wrong sign put
15 of 35 trace ends on a pad of another net.

The cut now leaves a block a paste can take. A KiCad pluck wrote
the sheet and no `layout.json`, and `sch paste` needs a pulled one -- so
the block had to be pulled, and a pull with no frame refuses while the
only other way to write a frame, `sch build`, draws over the geometry
the cut just kept. A cut moves nothing, so the block's sheet is still in
the donor's coordinates and the donor's frame is the block's frame:
pluck seeds `layout.json` with it and pulls twice, the second pull being
what says the first settled. Measured on node board, whose two blocks were
seeded by hand: both carry its `25.4, -15.24`.

A donor that never recorded a frame is plucked from all the same. The
seed carries the kept parts where the donor had them, and a pull with no
frame to read measures one by voting each placed part's offset between
the sheet and the layout -- the same numbers, the cut having moved
nothing. keys has no frame and gave up `prog-stdc14` with a frame
measured from 4 of 4 parts.

Pluck the same group twice to draw the ports a new `flag` line asks for:
the first pluck has no flags to read, so its terminals arrive as plain
labels, and `sch card` reports none. Write the flag lines against the
names the donor's sheet draws, pluck again, and `ports_from_labels`
makes each one a port wearing its direction and caption. The pull inside
a pluck therefore forces: both files changed, and the sheet is the one
just cut from the donor carrying the circuit file's own flags. Rename
the terminals to the block's own names afterwards, not before -- a
re-cut restores the donor's labels (`isense-ina180a1`: M1_ISEN is
motor_blocks' name for it, SHUNT is the block's).

What is left of a pluck is the part no tool can do, and the report names
it: the title is the block's own name, the plan paragraph is a
placeholder, and any net the donor's CAD named for itself (`N$0`,
`Net_9`) is still called that. `sch rename` is how that last one is
answered. A net's name sits in three files -- the circuit file's `net`
and `flag` lines, the labels drawn on the sheet, every `net` key in
`layout.json` -- and editing one of them strands the other two: the
sheet keeps a wire the next build redraws onto a net nobody named, which
cost a round trip. rename writes all three or none, refuses a
name the design already uses (that would join two nets), and re-records
the pair as agreeing so the next pull is not a conflict.

## The library: cards and paste

    sch card FOLDER [--note "..."] [--ok]   the block's card, drafted from the block, then ratified
    sch blocks                              every card under ~/tools/library/blocks, headline and envelope
    sch paste DESIGN BLOCK --as NAME IN=NET OUT=NET RAIL=NET   the block into the design, as a block named for it

A library block is a design folder under `~/tools/library/blocks` with
a card beside its circuit (`docs/card.json`, `card.py`): the chip
headline, the terminals with their captions, the envelope read from
the chip's pins.md by pin, the parts, a note, and where the
drawing came from. The tool drafts every line but the note; `--ok` is
the ratification, and `sch blocks` is how a block is picked.

Every terminal takes a net, and a paste that leaves one out is refused:
an unnamed terminal used to become a net of its own under the
copy's name, a dangling `USB_USB_DM` that reads like a wiring decision
and is not one. The refusal names each terminal left over, with its
caption, and the `TERMINAL=NET` to type. `sch card BLOCK` is where the
list comes from before you type the command.

`paste` copies, and nothing points back (less coupling; to
update, delete the block and paste again). The block's part and net
lines go into the design's circuit file with fresh refs under a
`block` line named for the library block (`ldo-lp5907-3v3`, a second
copy `.2`), and its drawing into layout.json under the same refs,
below everything the design has, so the next build keeps it and packs
it like any block. A terminal takes the design's net; a power net
keeps its name and the report says when the design has no such rail;
an internal net gets the block's name in front.

## KiCad

    sch build NAME.txt --for kicad       NAME.kicad_sch, every symbol embedded in lib_symbols

`kicad_out.py` writes the form KiCad 9 and 10 write (the demos shipped
with KiCad 10.0.6, symbols copied from its Device and power libraries).
Orientation is geometry: each
rotation or flip is its own library symbol and every instance sits at
angle 0. A net flag is a local label at the wire end; a supply port is
a power symbol named for its net, plus one PWR_FLAG per rail so ERC
knows the rail is driven. The file is mm, Y down, on a page chosen to
fit (A4 up to A0). Rebuilding writes the same bytes.

`kicad_in.py` reads the file back by geometry through the same
connectivity check the readers share (`touching.connect`), so
report, tiles, score and trace run on it. When kicad-cli is installed
(`KICAD_CLI`, PATH, or the app bundle under `~/Applications` or
`/Applications`) the build also runs KiCad's own ERC and exports
KiCad's own netlist (`kicad_cli.py`): an ERC error or a net that
disagrees with the circuit is a FAIL line, a warning is a report line,
and the two "no library table" ERC types are ignored because the
symbols are in the sheet. Without kicad-cli the report says so. This
is the one checker that shares no code with the writer; CI installs
KiCad from the kicad-10.0-releases PPA and runs it on the LFO.

The library beside the sheet (`kicad_out.write_library`):
`PARTS.kicad_sym` holding exactly the symbols the sheet embeds (the
design's own library, on the design's row of `sym-lib-table`, beside the
shared PARTS row), `fp-lib-table` with the one row PARTS on
`${PARTS_LIB}/PARTS.pretty`, `NAME.kicad_pro`, so the folder opens as a
project, and `parts.lock` (the parts repo commit it was written against,
a record, never a gate). Since a design carries no `PARTS.pretty` or
`PARTS.3dshapes`: every footprint and STEP is the shared library's, the
parts library's `kicad/` (`$PARTS_REPO/kicad`), which KiCad's
`PARTS_LIB` and every kicad-cli sch runs name. Every Footprint field is
`PARTS:<the part's own footprint>`, one per part (never a shared package
footprint like `PARTS:R0603`). A build says which parts the shared library
lacks a footprint or a STEP for. A packaged design (`pcb package`, its
`parts.lock` says packaged) keeps its own copies and tables. The gate
promotes the symbol library and tables with the sheet. With the tables
present KiCad's ERC reports nothing of any type on the LFO.

`NAME.kicad_pro` is the board's project too, and `pcb rules` writes the
fab floors and the net classes into the same file. So the sheet's keys
are merged into it, never written over it: the root uuid, the ERC
severities, `courtyards_overlap`. Promoted as a fresh skeleton instead,
it drops the fab floors and every net class: KiCad falls back to its own
0.2 mm minimums and a rebuilt sheet fails its already routed 0.1778 mm
tracks at DRC.

`sch pull NAME.kicad_sch` (`kicad_pull.py`) brings a KiCad save
back: placements, every label and power
symbol pinned to the pin its wire reaches (through junctions and from
mid-segment), every wire as a polyline with ends by pin, port, another
wire's vertex or a PWR_FLAG (KiCad's two-point segments merged through
bare joints; a joint a third wire passes through is a junction and
stays), each PWR_FLAG's place per net, where Reference and Value were
dragged, and the circuit file from the sheet's own view
(`kicad_in.SheetView`). A part's angle is read whole from the baked
variant and KiCad's instance: KiCad turns a symbol counter-clockwise
by the instance angle, then mirrors it in the sheet's frame, `(mirror
y)` flipping X and `(mirror x)` flipping Y (kicad-cli's netlist on the
flux module's J4 in all twelve orientations). The frame is
`kicad_frame` in layout.json, written by every build; a layout without
one gets the frame measured from the parts that stayed put, or a
refusal. A wire left hanging comes back as drawn and the build names
it. A part moved in KiCad without its wires leaves a label reaching no
pin; that label is reported, not pinned.

The build after a pull is a replay (`replay.py`): the layout
written back as it is, no placer, no router, no claims map, then the
same checks on the written sheet (nets, ERC, KiCad's netlist, the
LCSC fields). A finding is a report line, never a redraw; an overlap
is told, not failed, and the drafter's gate is not asked, since the
look is the person's. A replay that fails its checks leaves the sheet
in the folder where the person saved it. The placer runs when the
circuit file changed since the pull or a part has no placement, and
`--replay` forces a replay. Before this the placer re-checked every
pulled port against its own lanes, refused what KiCad had allowed,
left ten pins bare on a sheet that was already fully wired, and the gate
moved that sheet to build/sch/stale. `sch compare A.kicad_sch
B.kicad_sch` is the acceptance test: pins, ports, wires and nets that
differ, empty for the same drawing; the flux module replays to its
hand-edited sheet with only its 38 boxed power labels drawn as symbols.

Every LCSC field on a KiCad sheet is the filed part's id, never the
token the circuit file names the part by; a build and `sch check`
fail a field that is not (the flux module carried 92 MPNs there).

The look through KiCad's eyes: a KiCad build also cuts each
block's window from KiCad's own SVG of the sheet into
`build/sch/tiles/kicad/block-NAME.png` (`kicad_cli.block_tiles`; the
gate hashes `tiles/*.svg` only, so these are pictures, not tiles). The
review packet names both, and says to judge KiCad's: it is what the
editor shows, ours is the engine's view with the claims under it.

The board is pcb's: `pcb seed NAME.kicad_sch`, then info, look, put,
tuck on the `.kicad_pcb` (pcb/README.md).

## Not yet exercised

Multi-IC rows, IC pins exiting up or down, passive-to-passive chains
(spare row + warning), wire-to-wire junctions from the router. Out of
scope for now: buses, drawing a design of pages (pages are read and
pulled, not built), AGND/DGND glyphs, hidden power pins, one net under
two names.

## In KiCad

`~/tools/kicad-plugin` puts Pull, Add part and Status on KiCad 10's
toolbar; each button runs the same `sch` command on the open document
and shows what it said. Its README has the install line (a link into
`~/Documents/KiCad/10.0/plugins`, the API server on).
