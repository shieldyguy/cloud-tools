# pcb

A board from a reviewed sheet: seed it, place it by block, lay its
power, route it, and check it with KiCad's DRC.
**Boards are KiCad**: `NAME.kicad_pcb` beside `NAME.kicad_sch`, every
verb. `pcb --help` for verbs. Lives in `~/tools/pcb`, shim
`~/tools/bin/pcb`, registered in `~/tools/manifest`, installed editable
beside sch. Stdlib only; `gmsh` (the `[step]` extra) reads STEP for
`outline`; `rsvg-convert` makes PNGs; KiCad's own `kicad-cli` runs DRC
and renders. The suites are not in this export: they run where it is
built.

## Verbs

`pcb --help` is the list: it opens with the questions a board gets asked
(what is near a pad, does a via fit, what blocks a run) and the verb for
each, then every verb with its usage. `pcb VERB --help` for one. A copy
here went stale within days of each new verb, so there is none.

Order on a fresh board: seed, outline, `put` the parts a panel or
enclosure fixes. Then place by sections, the way to place anything bigger than one chip and
its passives ([docs/sections.md](docs/sections.md)): `pcb blocks
BOARD --group NAME REF ...` makes each logical section a KiCad group;
`outline --grow right 200` gives room, because `where` searches only
inside the outline; each section moves out there whole and is laid out
alone with `where --near REF.PIN`, `put` and `tuck`, and its own nets
wired; then each moves in whole among the fixed parts, the sections are
nudged against each other, and the outline grows back. On svf-bjt-3v3
this placed 36 parts beside three pots with no DRC error, where `tuck`
over the whole block had tucked parts onto the wrong op-amp pins. `pcb
keep BOARD placed` when the placement is done; bus each supply, then
ground; `pcb drc`. Signals: `wire` for the runs you can see,
`pcb astar` for the rest ([docs/routing.md](docs/routing.md)).

A move carries its copper. Every track end and every via is
a node; from the moved pads and from the pads that stayed, each node
is reached in some number of hops, and a node goes with the move when
it is at least as near to it as to the other side. A track between two
moved pads moves whole, a track to a part that stayed stretches into
a diagonal, a via on the way goes with its block and the long run
stretches. A T is split first so the joint can move. `move` takes any
selection: `"move J3 J4 HP SUSTAIN 40 0"`. DRC says what a stretch
costs; `reroute NET` lays the net again.

`put BOARD "drag X Y DX DY"` moves one copper joint: every via centred
at (X, Y) and every track end there, on either layer, so the tracks
on it stretch and stay joined. Board frame, Y up, like put: a
joint KiCad shows at (167.9, 115.1) is `drag 167.9 -115.1`. Refused on a
pad, which moves with its part. The dock's scoot left the sustain run
stretched across four audio tracks and two ground vias sitting on
stretched runs; one drag of the sustain joint 42 mm along its own
bottom-layer run and two ground vias stepped aside fixed all of it,
where `reroute` laid a 119 mm detour.

`where BOARD REF` ranks every spot a part fits. A grid around an
origin, the centre of the pads the part connects to, is tried at 0, 90,
180 and 270 degrees. A spot is clear when the part's extent meets no
other part's body and no edge, and its pads meet no copper on their
layers; copper under a body is not in the way, extents may touch, and a
track ending on the part's own pad is its own wire. Spots rank on
ratline, the straight millimetres from each pad to the nearest pad of
its net on another part, poured nets left out; `--near REF.PIN` ranks by
distance from that pin first. A pour stitching via under a pad refuses
nothing: the best line is followed by a drag for each. `where BOARD via
X Y` answers the nearest clear spots for one via, and says when it is
already clear. On the dock it ranked the MIDI opto's and buffer's
hand-placed spots first, the buffer's found a quarter millimetre from
where a hand had put it beforehand.

`outline --grow SIDE MM --into BOARD` moves every Edge.Cuts point on
that side's extreme and nothing else. Pours are not touched: a pour
vertex that sits on the edge line may belong to a pour that has nothing
to do with the edge, a keepout or a corner of copper, so stretching it
would be a guess. `pour BOARD --fit NAME` redraws one named pour as the
outline's rectangle and drops its stale fill; KiCad refills it on open,
or `drc --refill`. Refused when the name is missing or shared, or the
outline is not one rectangle. `outline --snap [TOL] --into BOARD` moves
each Edge.Cuts line end within TOL mm (0.05) of another edge's end onto
it: a top edge dragged in KiCad ended 12 um short of both side lines,
DRC's invalid_outline. `widths BOARD --set MM --at X,Y ...` writes a
width on the segment under each point, board frame as `strip --at`: a
hand-laid run narrowed to clear an 0603's pads. `heat BOARD LOADS` is
the steady rise from a hand-written table of each part's watts, the only
verb that needs numpy and scipy (the `heat` extra; a hand-rolled solver
to stay stdlib was not worth it). Its model came from a pcbnew prototype
on the client test board (4.2 W typical: mean +40 K, max +65 K, lumped
+38 K); the verb gives +40, +66, +38 on the same board at 1 mm instead
of 1.5. `pour BOARD --add NET LAYER --rect X,Y,W,H` lays a new solid
pour for one net over a rectangle, one fill priority above the pours
already on that layer, so a ground sheet poured first pulls back around
it. The H-bridge wanted one VIN bus below its drivers, not a wedge per
driver reaching under its thermal pad. Pour ground first, then each rail,
then route.

Update is KiCad's Update PCB from Schematic, driven from the promoted
sheet: parts match by reference, the circuit file's identity,
and the sheet path KiCad matches by is restamped, since a rebuilt
sheet deals its uuids out in another order. Nothing placed moves. The
board keeps its own net form, a table or names on the pads, so a board
KiCad 10 saved comes back the way KiCad wrote it. The first run put
the dock's eleven MIDI parts on a board already placed and routed by
hand; a seed would have thrown that away.

Every writing verb first copies the board to
`build/pcb/BOARD.before-<verb>.kicad_pcb`, one per verb, overwritten
by that verb's next run; a refusal comes before the copy. Seed keeps
`BOARD.seeded`. A state worth more than one rerun is a checkpoint:
`pcb keep BOARD NAME` writes `build/pcb/BOARD.NAME.kicad_pcb` and
refuses an existing name without `--force`; `pcb keep BOARD` lists
every saved state, the before-copies included, marking the one that
is the board now; `pcb back BOARD NAME` copies it over the board,
keeping what it replaces as `before-back`. The output-board board
was redone from `output.placed` four times, each time by a
`cp` typed by hand.

Every verb reads the board file fresh, so an edit saved in KiCad is
always seen. The
one map that could go stale was `build/pcb/blocks.json`, which the
seed writes and also writes as KiCad groups. Now the groups are read
first: `pcb blocks BOARD` and every put and tuck rewrite the map from
the file's groups when they differ, printing the change (`MCU: -R9;
LINE_IN: +R9; PAIR new: J5 J6`). A part in no group keeps a one-part
block that names it, else is a block of its own. Power nets and the
connector list stay as the seed wrote them.

`put` makes the move on a trial copy first and refuses a spot whose
extent (pads, silk, courtyard) lands on a part that did not move,
naming the pair; `--force` writes it anyway. A pair that already
overlapped is not held against a move, so pulling seeded blocks apart
is never refused. Put and tuck end with the OFF BOARD and OVERLAP lines
`pcb info` prints (R15 inside the 1/4" jack's outline cost four
rounds). Tuck itself already measures a candidate's whole extent
against every placed part through the claims grid.

`pcb look BOARD J3 --preview` draws the footprint alone at 0, 90, 180
and 270 degrees with its pin numbers and courtyard, and marks in red
every side where the body extends past the pads by a millimetre or
more, the number beside it; the four overhangs are printed per
rotation. Every connector rotation on a big board board was computed
from a pad table and then checked with a render.

`pcb fanout BOARD U1` is a fine-pitch escape at the board's own clearances (no 5
mil rule for it). Every surface pad whose net has another pad, ground and plane
nets included, gets a stub of its own width (at most 11.8 mil, 0.3 mm) from its
centre along its own axis to a via: out past the tip, or in under the body when
the part has no exposed pad, neighbours in a row staggered one out, one in. A
straight spot at any distance out to `--reach` wins over one jog (a 90 or 45
degree leg after the first leg clears the pad's end). A tracked pin and a pin
with a same-net via within 1 mm are left. U1 on the client test board, the
LQFP-64 at 0.5 mm: 47 of 47 with 17.7 mil (0.45 mm) vias at 7/7.9 mil. A part with an exposed pad goes
outward only, and at 0.5 mm pitch a via beside one pin's axis walls off the next
pin's stub, so every other pin: U5 on a big board board, 8 of 17. The pins
without room are named with their blockers, and each gets a picture.

Every pad the copper verbs could not reach gets a small picture:
`build/pcb/tiles/fail-<pass>-<REF.PIN>.png`, 8 mm square at 30 px/mm,
the pad ringed, every blocker the note names ringed and labelled, the
note under it. The report named the blocker already; the picture is
faster.

## Design rules

`~/tools/pcb/rules/jlc-2layer.json` is the house template: JLCPCB's
2-layer floors with the house wiggle room. Nothing closer than 6 mil
anywhere (JLC allows 4), 7 mil the habit for gap and trace, 6 mil from
a hole wall to copper (JLC asks 0.1 mm), 0.3 mm to a routed edge (JLC
0.2), one thermal spoke enough, silk never checked, a 0.3 / 0.6 via as
the everyday one with 0.3 / 0.5 the floor. Each number carries its
reason in the file. `pcb rules BOARD` writes it into the project beside
the board, keeping everything else the project holds, and runs the
DRC; `pcb seed NAME.kicad_sch` applies it to every new board. A second
template is another .json in the folder; `--list` shows them.

`NAME.kicad_pro` is the sheet's project file as well as the board's, so
`sch` writes it too: its ERC severities and the sheet's root uuid. Both
tools merge into it. A fresh skeleton project written over the top
instead drops the floors and every net class; KiCad falls back to its own
7.9 mil (0.2 mm) minimums and DRC fails the already routed 7 mil tracks.
`pcb update` and `pcb drc` say
so when the project beside a board carries no floors.

`pcb drc` is the referee after every copper pass, and bus and ground
end by printing its report. Errors are counted by kind, errors first;
`clearance`, `shorting_items` and `track_dangling` findings are quoted
in full with the items KiCad names; `unconnected_items` is one count,
since every pad on an unrouted board wants a track. `--all` quotes
everything; `-o` writes the same report as JSON. The first run on the
big-board board found two shorts: SW1 had been moved in KiCad
onto a +3V3 drop after the copper was laid.

Seed is the schematic: every part at its sheet position
scaled by 1/4 about one origin, no relax, overlaps counted and reported. `--islands`
is the old seed, blocks shrunk to their own centres in a row. A layout
with no blocks is refused: it made 25 one-part islands.

`put` moves a part, or a block as one rigid group (`build/pcb/blocks.json`,
which seed writes; move only, a block has no one angle). mm, degrees
CCW, Y up. A move there and back leaves the file byte-identical
(`test.sh`). Angles are normalised to one turn. It refuses nothing
about order: a part moves when you say so. A locked part (KiCad's
lock, a hand placement) is refused by name.

`tuck` (the rules for a satellite): a trace leaves an IC pad along
the pad's own axis and runs straight to the passive, never a diagonal,
so the search is one-dimensional, outward along the pin's line; two
neighbouring pins that both take a passive stagger, the second past the
first; the gap off the chip, pad edge to pad edge, is 60 mil on a chip
pitched under 1 mm and 19.7 mil (0.5 mm) on a coarser one (`--gap`, `--tight`);
parts point out (`--lie out`); a second pin's wire may take one bend;
the whole component claims space, pads, courtyard, silk. Always place,
don't route: a part whose spot is clear but whose wire is blocked is
placed unwired; a part with no spot is parked in a column beside the
block and says so. The satellites are every other part in the anchor's
block that shares a net with it; a locked satellite is left and listed.
No size rule: a rule with "unless" in it is policy, not a machine.

`wire` maze-routes one pair. A batch on a placed board made 30 to 176
bend staircases and five of 22 were kept, so a batch is refused.

`envelope` makes a board's printable stand-in, one solid STEP: the
board with its own edge and holes, and each part a plain block as tall
as the part. KiCad's STEP export of the board is read once (kept in
`build/pcb/envelope/` until the board changes); the board body's outline
is `outline`'s; each other solid is wrapped by the convex hull of points
along its edges, seen straight down, with no surface meshed, and the
wraps of one part (one top-level name in the assembly, KiCad's
reference) are joined. A row of pins nearer than `--gap` is one bar. A
hole a part reaches into is filled; the rest stay open, round ones as
true cylinders. `--flat` leaves out what hangs under the board. About
10 s on a 45-part board.

`outline` reads the STEP through gmsh and prints what it finds,
writing nothing: the board's top is its largest flat face with a +Z
normal, the outer loop the outline, inner loops cutouts, a lone circle
a hole. Lines and circle arcs are exact (start, mid, end); other curves
sampled to `--tol`. The STEP's origin and axes are kept as they are; a
tilted board is unrolled into its own plane. Body names come from the
assembly tree in the STEP text (`steptree.py`), so naming an occurrence
`J1` in Fusion is what makes it matchable later.

## KiCad

    pcb seed NAME.kicad_sch                NAME.kicad_pcb beside the sheet

The board is written here, not by KiCad's Update PCB (`pcb/kicad.py`):
from the netlist kicad-cli exports from the sheet (refs, footprints,
nets, each symbol's uuid path) and the footprints `sch build` wrote
beside it, every part at its sheet position scaled by 1/4, Y turned
over into KiCad's frame, a group per block, a placeholder outline,
`build/pcb/blocks.json`. Then KiCad's
own DRC with schematic parity is the check that the board is the
sheet, and `kicad-cli pcb render` the look (`build/pcb/tiles/look-board.png`).
On the LFO: zero parity findings of any type; what is left is unrouted
nets and the overlaps a seed reports.

What a placed board requires: a placed footprint's pads and texts carry the
footprint's rotation in their own angle with coordinates left in the
footprint's frame (KiCad's demo board, a part at 90 with pads at
`(5 0 90)`); without it every rotated part failed the library match.
Net names are KiCad's own (`/TRI` for a local label) or parity says
conflict. A footprint is a package many parts share, so LCSC, MPN,
datasheet and description are stamped on each placed instance from its
symbol, as Update PCB does. Without kicad-cli the netlist comes from
sch's geometry reader and DRC is skipped, with a line saying so.

`kicad.load` reads the board into the Board model (`board.py`: mm, Y
turned up, angles counter-clockwise) every verb works on; `apply_moves`
and `apply_tuck` write put's and tuck's changes back. A rotation written by put
or tuck turns every pad's and text's own angle with the footprint, so
KiCad's library match holds afterwards; a tuck's wires are `segment`
records, KiCad's own form for a routed track. `side` is refused on a
KiCad board: a flip mirrors every item, which is KiCad's to do. Track
width and clearance are KiCad's defaults (7.9 mil, 0.2 mm) unless told; the net
classes live in the project, not the board. `outline --rect W H --into
NAME.kicad_pcb` gives it a plain rectangle in KiCad's frame.

Two things a KiCad board learned on the output-board. Tuck holds every
connector for the length of a run, and anything in `--hold`, in memory
only: nothing is locked in the file, because KiCad's lock hides a part
from selection.
That gives a stationary target: a panel connector stays put while its
block is tucked around it. `put ... "lock J1"` and `unlock` still write
KiCad's own lock when one is wanted. And a track a tuck drew from a pad
that has since moved is a stub: after every put and tuck, any segment
with an end on no pad and no other segment is dropped and counted
(`kicad._drop_dangling`), and a re-tuck ignores the tracks of the parts
it is about to move instead of parking them on "trace". The review gate is sch's: an unanswered
sheet does not become a board.

## Ground and power

Ground is routed by not routing it: one pour over the whole board,
top and bottom, and a via beside every grounded pin that is not a
through hole; then the return paths are worked out by hand and traces
moved until every one has a straight shot. `pcb ground` does the
first half: a via 0.8/0.4 beside each surface-mount ground pad, one
clearance off it, out from the part's centre where there is room, no
track to it (the pour makes every ground join), and one
zone on F.Cu and B.Cu for the net, unfilled, last in the file
(KiCad fills it). Pads with no room are named;
the pour still reaches them on their own layer.

A supply is a bus: `pcb bus BOARD +5V --y -16` lays one 19.7 mil (0.5 mm) track
on the bottom at that row (default: the median of the net's pad rows)
and, from every pad, a vertical drop on the top to a via on the row; a
pad beside the row gets its via alongside; where the top is blocked
the via sits beside the pad on a stub of the pad's own width and the
drop runs on the bottom, one bend allowed (U5.14 on the output-board:
out the north tip of a QFN pin, a via, south under the chip to the bus); the rest are named with what stood in their way. The bus refuses a row
that crosses another net on the bottom. Both verbs check every via and
track against the claims grid and claim what they lay, so the second
bus keeps off the first. `--layer F.Cu` (or In1.Cu on four layers) puts
the bus on that layer: a pad on it drops straight on with no via, the
rest drop to a via on the row. Its width is `--width`, else `--amps` by
IPC-2221 on that layer's copper, else the net's class. Before it writes,
KiCad fills the pours with the bus and without, islands kept: a bus that
splits another net's pour on its layer, or leaves a pad touching none
of it, is refused naming the piece cut off (faders A: the +5V bus
on the bottom, and a band hand-drawn from pour rectangles on the top
in its place). Power goes first, then ground takes what is
left: the
other way round the ground vias took the room every drop needed.

Every track and via is also measured against every other net's pad
as the rectangle it is, not gridded: the grid's clearance rings are
nearest-pad-wins and a QFN pitch puts one cell in two rings.

Two facts about the grid: copper wins over a pad's
clearance ring and over a part's body (a via inside a pad's own ring
stayed the pad's, and that pad's drop ran through the via), and a cell
of slack is added to every track's claim because the grid samples cell
centres and KiCad measures exactly. Vias load as copper on both layers.

`pcb info` ends with `OFF BOARD` and `OVERLAP` lines, the two lists worth
reading after every move; and `tuck` refuses to run with no block map or
no power nets instead of moving every part that shares a net.

The bus finds its own row: every whole millimetre of
the board's span, a millimetre in from the edges, is tried on a copy
of the claims grid, and the row reaching the most pads is laid; ties
go to the least copper, then to the row nearest the pads' median. The
scan is printed as runs of equal score (`-44..-41 10 of 12, -40..-38
11 of 12, ...`) so the choice can be read, and `--y` still overrides it.
About a third of a second a row. On a big board board the hand-
picked +3V3 row reached 10 of 12 and the scan's reaches 11.

A pad whose same-net neighbour is already on the bus, by a drop or by
a link of its own, and nearer than the bus row is, gets one link on
its own layer and no drop: straight, one bend either way, or for two
pads in a row with another pad between them a U off the row. The link
is the pad's own narrow width. Pads left unreached after every drop
get a second try at a link, since a neighbour may have dropped later.
big-board: R3.1 to U1.2, C6.1 to R3.1, C2.1 to U2.3; four fewer vias.
C7.1 stays unreached: the +5V drop from J6 runs up the top layer
between C6 and C7, SW1's pads sit north of it, its own ground pad
east, J6 south. A placement fact; the report names the blockers.

## Open

`wire` says "blocked by a diagonal" on runs with nothing between; a
preview of one footprint at 0/90/180/270 with its pin numbers and mouth
marked, before it is placed (every wrong placement on a node board night
was a rotation guessed); a claims grid of pads plus clearance and
courtyards rather than extent boxes; `where` and `map` as in sch; the
QFN fanout case, a second cap behind the first on a taken pin (two
chains side by side, port, cap, ground each; the review loop, not a
rule).

`outline` from a STEP reads and prints a body's outline and writes
nothing; a new KiCad board with a Fusion body gets `--rect`; the body's
own shape onto a KiCad board is not built.

## Both sides

Double-sided work is ordinary here, so a part's side runs through the
whole set. The circuit file says it: `part C7 0603B104K101NT 100nF
side=bottom`, and the seed puts that part on the bottom. A side change
is KiCad's own flip, run over the API of the
pinned KiCad 11 build (kipy in vendor/kipy-venv):
`FOOTPRINT::Flip` about the part's position, left-right, saved by
KiCad, so the file holds exactly what the editor writes: layer B.Cu,
geometry mirrored in x, rotation 180 − r, every layer swapped front for
back. Measured against pcbnew's own pad positions and against
the API's; the loader reads a flipped footprint to the same numbers.
Without kipy a side change is refused, not imitated. `put
REF X Y DEG bottom` and `side REF bottom` both go through it. A tucked
part takes its chip's side.
