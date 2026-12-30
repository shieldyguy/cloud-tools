# The circuit file's placement lines

The lines a circuit file carries beside `flag`, `plan` and `block`, and
what each one means to the placer and to `sch check`. `sch help-format`
prints the one-line form of every one of them from the table below.

## Defaults and overrides

`face`, `drops`, `rail`, `room` and `clear` are defaults. The placer
applies them with no line in the circuit file, from the netlist and the
symbol alone, and the predicate checks them on every sheet. A line
overrides a default where the derivation cannot settle it. The known
case is a part between two rails; the README already ranks that (the
higher rail stands up, a net feeding an IC supply pin outranks a
declared reference), and a line settles what the ranking does not. An
existing circuit and a pasted block get the defaults with no line
written.

`column` and `group` have no default. They are the taste lines, and
they are only ever written.

## The lines

They go in the circuit file beside `flag`, `plan` and `block`. They are
part of the design, not of one drawing. A pasted block re-places
correctly because it carries them; today it can only carry frozen
geometry, which is what the pull-twice, frame-seeding and adopt
machinery all exist to protect.

    face REF.PIN up|down|left|right   that pin points that way
    drops NET on REF SIDE PIN ...     one symbol per pin, nested by rank, off the named side
    rail NET on REF.PIN               the part's one rail symbol hangs on this pin
    room REF SIDE N                   N grids beside REF that no part may take
    group REF REF ...                 carried; the placer does not read it (pin-blocks)
    column NAME after REF             the router wires these parts to each other first, however far; the placer does not read it
    clear N                           grids of wire between any two pins, sheet-wide
    lane REF over|under               the return REF is part of runs over (or under) its signal path, not where its input says
    draw REF ... NAME [REF.PIN] [via REF ...]   these parts take the named precedent (a template of
                                      pin-blocks.md, a sheet in examples/pin-shapes) from that pin, through those series parts
    bypass CAP REF.PIN [REF.PIN ...]  the chip pins this cap decouples; adjacent pins on one rail share one cap; the cap runs from a rail (a net on the `power` line) to ground, so a block's flagged IN/OUT takes no bypass line, and nor does a rail the block makes (`flag +3V3 out`): an LDO's or a buck's output caps are its filter's, not decoupling, and the line is refused with that said
    bypass CAP bulk                   a rail's bulk cap, serving no pin: drawn apart, in the row above (an out rail's bulk cap takes this form)
    tuck REF [MIL]                    a board anchor: `pcb tuck BOARD` with no anchors takes these lines in order, MIL off REF's pads
    near REF.PIN REF.PIN [REF.PIN ...]   these pads sit together on the board, as a chain: each within 3 mm of its nearest partner already down; `pcb tuck` places the parts in the order the lines first name them
    near U1.PGND C3.2                 a ground pin as the point: a switcher's PGND, a shunt's ground side; distance is to the partner pad's nearest edge, so a wide pad is met from beside the chip (thermo C1)
    tap PIN PAD                       PIN's only copper is one run from PAD on its own net: FB sensed at the output cap, VDD fed through its bypass cap
    put REF [DEG]                     the root of the block's put lines, DEG its turn on the block's own board (0 unsaid): there it stands where it stands, on a host board it is the part the board placed
    put COMMAND                       one `pcb put` line as it was accepted, relative to parts already down, in the order the parts went down: `pcb put BOARD --lines` replays them, `pcb stamp` replays a library block's about the root; a plain put is written `put U1 30 -30 180`, its own `put` word dropped (`put put U1 ...` reads too)

`clear` defaults to 1, and to 2 at a junction, and a join on a pin's
tip is a finding on its own.



`bypass` is the one line the netlist cannot replace. Every cap
on +3V3 is on the same two nets, so the survey read them all as bypass
from the first pin on the rail; the line says which pins. A cap the
file is silent on stays in the decoupling row and the build says so.

`tuck` is the one line the board reads and the drawing ignores.
Which part anchors a block, and how far off it the rest sit, is a
choice made once per design; typed on the command line it was fourteen
anchors and four gaps retyped every run on Micro J.

`near` is the second line the board reads and the drawing ignores. The
netlist says what connects; `near` says which of those connections are
short, from the physics: a switcher's input cap across VIN and GND, its
ground pin and the caps' grounds in one knot, the inductor on SW. A line
may span nets: a cap's two pads beside the pins they span is one line. `pcb
wire --near` joins the pads of each net on it; tuck reads them all as
placement. A line is a chain, not a clique: each pad links to its nearest
partner already down on the line, within 3 mm pad edge to pad edge, and the
near table reads a line by its longest link; a ground knot of four caps is
C9's ground beside C8's, not all four within 3 mm of each other. The lines
are written in the order the parts go down, hottest loop first: the order
is the designer's, figured out once per block, and tuck does not guess it
(four guessed orders each broke a different part of the AP63203). The parts
within a line go in the order named, and no rule reorders either: a board whose loop comes out wrong gets its
lines reordered, never the tool. tuck reads them on any group, a stamped
block included; `pcb stamp` is the other verb, for a saved block layout.
`bypass` stays: its name carries what kind of cap it is.

`tap` is the third. For most nets any pad may join the rest; for
a few the topology is the circuit. A buck's FB senses the output at C8,
not wherever +3.3V passes; a VDD pin's rail arrives through its cap. `tap
U3.1 C8.2` says U3.1 is a leaf off C8.2: `pcb wire --near --easy` lays
that run first and lands nothing else on U3.1 or the run, and `pcb drc`'s
grade names a tap whose pin has other copper.

`put` is the record of doing, not a rule. A block placed by hand with `pcb
put`'s relative forms (`C3.1 beside U2.1, C3.2 up`) is its put lines: the LDO
in two, tia in three. `near` says which connections are short; the put lines
say where each part went, in the designer's order, and replaying them rebuilds
the block within 0.05 mm. A line is one put line, `;` between its commands,
because a put line is all or nothing and a relative command sees the commands
before it in its line. The first line is `put REF` alone, the root: the part
the block stands on, which the board places (stamp's anchor). Nobody writes
these from text: every line put accepts is appended to build/pcb/BOARD.puts,
and the designer curates that transcript into the circuit file. The refs are
the board's (a split part's one footprint, U1, not U1A), and go through
paste's ref map and `sch rename` like every other line's. A plain `put REF X
Y` is a spot on one board: a record replays it there, stamp refuses it. Put's
pose words (`up`) and a `move` or `rot` are the board's frame, so stamp reads
the lines about the root as the host turned it: the root line's DEG says how
it stood on the block's own board, and the words turn by the difference, a
quarter turn at a time (C3.2 up beside a U5 turned a quarter is C3.2 left).
Put's words are put's; the record adds only the root line.

`face` names a direction, not a net. The pin's net is in the netlist.

`draw` names a precedent. The names are the templates the
placer reads off the nets (`templates.py`: bypass, hang-to-ground,
hang-to-rail, series-then-flag, series-then-hang, series-hang,
series-between, bridge, rail-to-rail) and the two shapes it draws by topology
(one-above-two-below, connector-fan); each is a signed sheet in
`examples/pin-shapes`. A named part takes the name over its reading,
the pin over the pin it would have found, the `via` list over the
chain it would have walked; under one-above-two-below the series part
nearest the node stands from the pin and the named parts are its
legs; under series-hang each named part is reached through the ones
before it, and the chain stands in one column. The build's `draw:` report lines say `(the file's draw line:
NAME)` for a part the file spoke for, and a fork the file asks for on
a node with no legs is reported, not drawn. The report lines are the
machine's half of this vocabulary; the file's line is the other half.
Not built: reading the pitches off the exemplar sheet at build time;
today they are the constants in `pinblocks.py`, read off the reference sheets by
hand.

Six of the eight lines carry refs. Each goes through the same ref map
paste uses to rewrite the `block` line (`paste.py`, `ref_map`) and
through `sch rename`. Parsed in `circuit.py` beside `flag`. None of them
changes `netlist_sha`, which already hashes only parts, nets, power and
blocks, so a pulled drawing still replays after a line is added.

## Two directions, one definition

Each line is a predicate over a layout and a constraint the placer can
satisfy. Write the predicate first. `face` verifies as "R3's pin 2 is
its topmost pin" and asserts as "when placing R3, choose the rotation
that puts pin 2 up." A rule that can only be asserted cannot be checked
on a drawing a person made. A rule that can only be checked cannot fix
anything.

## Where the predicates live

In `check.py`, beside `rail_orientation` and `boxed_rails`, surfaced by
`sch check` and `sch review` as findings, not FAILs. No new verb: one
command to grep. A predicate becomes a FAIL once it is silent on the
three reference sheets and the placer asserts it.
