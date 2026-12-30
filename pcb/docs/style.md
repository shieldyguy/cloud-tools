# Placement style

Six rules for where a part stands on a board. They act in the layout
reviewer's packet (sch/reviewers/layout.md) and in `pcb tuck`; rule 3 is
not a rule but a case-by-case call, and rule 4 holds when possible.

## The rules

1. Satellites stand in a column on the side of the chip whose pins they
   serve: one standoff from the pin tips for the whole column, every part
   the same orientation, one per row, in pin order. The standoff exists
   for egress: the other pins on that side must get out between the chip
   and the column, so it is a parameter of the verb, set per board, and
   3 mm is a workable first number. (A chip's right side: C25 C29 R16 R17
   C32 R19 R18 at one x.)
2. Bypass caps lie in a row parallel to the pin row, standing
   perpendicular to it: one pad toward the chip, the other toward free
   board for its ground via. Caps declared for the same pin (`bypass CAP
   REF.PIN` lines naming one pin) sit right against each other.

   The standoff: parts stand 100 mil off a fine-pitch row and 60 mil off
   a coarse one, pad edge to pad edge, for every placement (tuck, put,
   move and the relative forms), not only the relative forms. Pitch, not
   the chip's size, decides: a 0603 against a 0.65 mm TSSOP blocks egress
   too, and a 1.27 mm SOIC is coarse. Fine pitch is a pitch under 1 mm
   with more than four pins in the row: a QFN, a TSSOP, a USB-C's 0.5 mm
   row. A little six-pin part (a SOT-23-6 at 0.95 mm, three to a row) is
   coarse. A part with no row of pins (a two-pad passive) asks no
   standoff. `gap MIL` on a command overrides; a put inside a row's
   standoff is not refused: the legaliser (legal.py) slides it to the
   nearest legal spot and says so. One definition, pcb/pcb/tuck.py
   `standoff()`, read by the legaliser, propose, egress and report. Tuck
   starts each part at its pin's standoff and never lands inside a row's;
   a `tuck REF MIL` line, REF:MIL or --gap names a gap of its own.
3. Series parts sit where the circuit needs them: they bridge two
   entities, and which one they sit nearest is decided by the other
   rules, case by case. (A chip's output caps and resistors by the
   connector they feed, not by the chip.)
4. A connector sits across from its chip with the pin order matched, so
   the bus fans straight. When possible.
5. A chip's rotation serves its satellites and its place on the board,
   never the library's default, and it is chosen together with the pin
   assignment: on an MCU the pins are free and both are chosen to suit
   the board; on a DC/DC the pins are fixed and the rotation follows the
   function and the location. Interactive, back and forth.
6. Any group of satellites sits on the side of the chip it serves.

   Read with rule 2's via (one rule for propose and report,
   pcb/pcb/sat.py): a ground pad's room for its via comes first, and a
   side with no room on the board -- a row 2.5 mm off the edge -- is no
   side to ask for, because the via ends up squeezed in front of the
   chip's own pins.

`pcb report BOARD` measures rules 1, 2, 4, 5 and 6 on a placed board, a
line per miss with the move that clears it; `pcb report --help` says how
each is measured.

The gap in `pcb tuck` is a floor, not a standoff: left to itself tuck
walks each satellite outward along its pin's line until a straight wire
fits, which puts a bypass cap 8 to 9 mm out and still calls it tucked.
The standoff above is what holds it in.

## Blocks

A block carries no pour: a pour is a layout decision, not a block one,
and the board a block lands on decides its pours. A trace under a chip
body is not a fault by itself.
