# Awesome: what a block has to be

A block is called clean two ways that do not know about each other.
`sch build` says DONE when the netlist is right and nothing overlaps.
The drafter says `beautiful: yes` when a picture reads well. This says
what both together mean, in terms a machine can compute, so a block is
one word rather than two opinions.

## The four, and the one that could not be written

A block is **awesome** when all four hold. Any one failing is a block
that is not ready to paste.

**1. It builds.** `sch build` ends DONE. The netlist off the sheet is
the netlist in the circuit file, no pin is bare, no claim is violated,
KiCad's own ERC is quiet. This is the half that cannot be argued with.

**2. Convention is kept.** All five placement predicates silent --
`face`, `drops`, `rail`, `room`, `clear` -- except where a line in the
circuit file settles the case (`face D1.2 up` for a part between two
rails the ranking cannot separate). A rule that fires on a reference
drawing is a wrong rule, and it is fixed rather than waived.

**3. Nothing collides.** No overlap finding of any kind: part on part,
port on port, text on text, text on a symbol, a wire through a body. A
drawing whose pieces sit on each other is not readable at any level of
taste.

**4. It was looked at, and recently.** A drafter answer recorded for
every tile, against that tile's CURRENT hash, saying `beautiful: yes`
and `move first: nothing`. A stale answer is not an answer -- the tile
it was about is gone. This is the visual half and nothing derives it:
it costs one look per tile and it is the only criterion that cannot be
computed.

**5. There is no fifth.** Arrangement has no number. Two were measured
and neither separates a good drawing from a bad one:

Crossings per part separates nothing. The threshold works out to a flat
1 for every block of fourteen parts or fewer, since `parts // 10` is
zero there, and it fails reference drawings that read well -- 21
crossings on a node board, 40 on stepper-driver, 20 on usb-c-esd-5v. A
gate that fails the good drawings is worse than no gate. Snakes, the
other half, is zero on every block and has never fired.

Net span -- the bounding box of a net's pins against the smallest box
that would hold them -- says nothing on rails, because a ground net
legitimately reaches the whole sheet. Restricted to signal nets it still
does not separate: reference drawings run +4 to +102 grids over their
floor and the placer's run -3 to +86, so no threshold passes one and
fails the other.

Both are reported by `sch grade`, under `numbers`, because they are
worth reading beside a look. Neither decides anything.

**That is why criterion 4 exists.** If arrangement could be computed,
the look would be a convenience. It cannot, so the look is the
instrument, and a block that has not been looked at has not been judged
on the half where drawings actually lose.

## What this is not

Not a score. A block does not get 3 out of 4 and ship. The four are
gates because each catches a class the others are blind to: a netlist
can be right while the drawing is a staircase, a drawing can read
beautifully while two rails are silently one net, every predicate can be
silent because every predicate is broken, and a check can pass because
it crashed.

## Believing it

`sch grade` computes 1, 2 and 3, and reads 4 off the review file. Every
criterion it reports must be one it has been seen to fail, on a block
known to break it, before its silence is worth anything. A gate nobody
has watched fire is not a gate.

## `clear` is measured pin to pin

`clear` asks for at least one grid of wire between any two pins, two if
there is a junction -- pin to pin, with a dot on the way. Held as pin to
junction instead it fires on a bypass cap tapping a rail run, which is
how a bypass cap is drawn: a tee over a cap reads fine at half a grid.

`route._join_or_port` joins a net at its nearest cell, half a grid off
the joining pin's tip, which reads as making a three-way node
impossible. It is not: the nearest cell is the nearest cell of the NET,
which on a net wide enough to have a junction is usually nowhere near
the pin. Counted over fifteen built sheets, 43 of 66 junctions already
sit 2 or more grids from the nearest pin of their net, out to 8 grids on
a +24V bus; the 23 under 2 are the findings.
