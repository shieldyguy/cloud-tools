# Sections: a board placed block by block

A board is placed as sections: each logical block laid out alone, off by
itself, with nothing else to collide with, then the blocks brought among
each other and nudged. The verbs are built for that shape. Silk is part of
each step, not a pass at the end: a part's name is placed with the part.

## The shape

1. The parts the world fixes go down first, with `put`: pots, jacks,
   connectors, mounting. `--hold` names them to propose, `--blocks` too:
   a block's own placed parts are drafted again with it unless held.
2. The blocks are the circuit file's `block` lines (`pcb blocks BOARD`
   reads the map back; `--group NAME REF ...` makes one by hand). A chip
   shared by several blocks tends to sit in the one most of its pins serve.
3. `pcb propose BOARD --blocks` drafts each block in turn, clear of the
   rest, about its root (its `tuck REF` line, else the part its lines name
   most): build/pcb/BOARD.propose-block-NAME.txt each and
   BOARD.propose-blocks.txt together, one picture, nothing moved.
   `pcb put BOARD --lines build/pcb/BOARD.propose-blocks.txt` takes them,
   a line edited first if wanted, or one block's file alone.
   `pcb propose BOARD ROOT` does one block and takes its draft 1.
   A block with a record (`put` lines in its circuit file) is laid down as
   recorded by `pcb stamp`.
4. Look: `pcb look BOARD`, `pcb egress BOARD`. One part off is one put
   (`pcb put BOARD "move C3 0 -1"`, or in words about its neighbour;
   `pcb where BOARD C3 --near U1.4` lists the spots). A block that looks
   wrong in several places is usually a line: change it and propose again.
   A put draws no picture: it prints what its checks found (a forced part,
   a short onto a pad, copper opened, hanging tracks, polarity) and the
   window of what it moved, and its `next:` line is the `pcb look` that
   draws that window; `--look` draws it in the same run. The silk picture
   is the first look; looking again with the silk off, the pours or one
   layer is part of looking: run the `pcb look` lines each picture prints
   whenever something is hidden.
5. The block's names, while it is still alone: `pcb silk BOARD R3 C8 U2`
   (its parts) puts each label beside its part, off pads, other silk and
   the edge. A label with no clear spot is named with what blocks it: open
   the block there with one put, then silk again. A header's pin names go
   down the same way when the header is put (`pcb silk BOARD --pins J1`).
   A block is placed when its silk is good.
6. A whole block moves as a block: `pcb put BOARD "move NAME DX DY"` on
   its group. Moving its members one at a time to the same place is how
   satellites come off their pins.
7. The nudges between blocks last, and the names with them: `pcb silk
   BOARD --crowded` places again every label a neighbour now crowds.
   `pcb keep BOARD sections-placed` saves the state under a name. The
   placement look (`pcb review`) is refused while a shown label stands on
   a pad, on other silk, on another label or on the edge.

## What the lines say

A `near REF.PIN REF.PIN ...` line is a chain, not a clique: each named
pad links to its nearest partner already down on the line, the root's
pins counting as down. A line carries the arrangement, not only the
electrical need: the loop first, the pads that sit together, in the
designer's order, and that order is the order they are placed. A pad on a
ground net is no link; ground pads get their via room. A `bypass CAP
REF.PIN` line links the cap's supply pad to the pin. The standoff off a
row of pins is the tool's (`pcb put --help`). `pcb propose --help` is the
account of how a draft is found and what its terms mean; `sch help-format`
lists the lines.

Fewer lines, and good ones. A near line says this placement matters; a
part with no line goes where there is room. Boot pull-ups, boot buttons,
indicator LEDs and programming headers usually need none. A block that
places badly is first a finding about its lines: fix the lines, not the
search. A line cut on electrical grounds alone (a ground pad, an output,
a pull-down) has usually made the board worse, because the line carries
the arrangement too.

## Measuring a placement

Several terms beside the picture, no single score: legal, the near links,
lanes open (egress), vias and failed nets after the house chain,
footprint. The house chain's verdict is the routing evidence; a quick
route at another router's defaults is a different workflow and says
little about this one.

Where a satellite stands is one rule, read by both verbs (one
rule for propose and report; pcb/pcb/sat.py): its ground pads keep room for
a via, away from its chip and out of every row's standoff band, the pins' way
out; then it stands on the side of the pins it serves. `pcb propose` searches
only a part's slots of the best class there is; `pcb report` names a part
worse than the best of those same slots, and its move is that slot. A side
with no slot on the board (a row too near the edge) asks for nothing.

Egress reports, it does not gate. Open lanes are the strong default; a
near line that closes one is the designer saying these pads matter more
than a neighbour's lane, and the agent says so in a sentence. When a
placement reads better than the terms score it, the gap is the finding:
name the term that would have sided with the eye.
