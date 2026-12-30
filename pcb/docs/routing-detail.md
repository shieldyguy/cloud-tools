# Routing, the detail

What stands behind routing.md, the card an agent routes by: the reasons
and the measurements. How astar works is astar-router's own README.

## The rules

- A failed net or an ugly run goes back to placement. Nobody tries a
  second route order on the same placement: a corner that defeats one
  order defeats the next twenty, and the fix is parts moved (thermo: 23
  orders round the USB-C corner, then three parts moved). On a board open
  in KiCad 11, `pcb move BOARD REF X Y` makes that move with the part's
  copper: KiCad's router drags the footprint and shoves what is in the way
  (the build's patch 0002, DragFootprint), DRC-gated, with astar routing
  what the shove cannot clear. It is a footprint drag, not track dragging.
- A rail with a plane is never routed as track: a net poured on an inner
  layer reaches it by a via beside each of its pads. The control board's +3.3V,
  poured on In2, once came out routed whole on F.Cu. `pcb drc`'s `planes:`
  line counts it.
- A `near` line never lays ground: GND pads in one are placement intent,
  joined by the pours and vias.
- Widths come only from the circuit file's `class` lines, onto the
  board's .kicad_pro by `pcb update`.
- Nothing is locked by default. `pcb wire BOARD --lock` and `pcb put BOARD
  "lock net NET"` are explicit asks.

## Class widths by pitch

JLC standard floors: track and space 5 mil (0.127 mm), via 23.6/11.8 mil
(0.6/0.3 mm), which is the house via too; a 7.9 mil (0.2 mm) drill costs
+$56 at JLC.

Tracks are drawn at the Default class's track and clearance, sized by the
narrowest pin pitch on the board (pcb/pcb/minimums.py): 7.9 / 7 mil (0.2 /
0.1778 mm) at 0.65 mm pitch and up, 6 / 6 at 0.5 mm, 5 / 5 at 0.4 mm, the
widest that also turns a fine row 45 degrees whole. `pcb seed` sets that
when the circuit file names no Default.

A class the circuit file names is held to the part alone: the pads stand
the clearance apart, and a track leaves a pad straight with the clearance
to the next pad and to the next pad's track. 8 / 5 and 8 / 7 leave a 0.4
mm QFN on 0.2 mm pads; 0.2 mm of clearance does not where a footprint
stands its pads 0.1988 apart (the CH32X035G8U6's: KiCad's DRC quotes the
pads). How the row fans out is the router's: astar joined slider-3 at 8 /
5 and at 8 / 7 with KiCad's DRC clean. seed and `pcb update` refuse a class
the part cannot take (a board with routed copper is warned and updated); a
route that fails at a fine-pitch part reads the class line first.

## Project rules

    pcb rules BOARD --template jlc-standard

writes the floors above, copper to edge 11.8 mil (0.3 mm), the Default
class and a 2 mil (0.05 mm) mask expansion into the project. A board whose
edge rule is wider (the control board's 19.7 mil, 0.5 mm, from its import) keeps it: a
template beside the design with that one number changed (the control board's
docs/rules-board.json). Other classes keep their own widths; a class via
under the floor takes the Default class's via, and the rules line says
which.

A part that still cannot escape at its class gets a `.kicad_dru` rule of its
own, `pcb rules BOARD --part U1 0.127` (U1's pads to anything, at what its
pitch allows, never under 5 mil). Delete a rule the floors make moot.
Escape by fanning further out, or inward under a body with no exposed pad;
never a via in a pad (client).

## Exposed pads

`pcb thermal BOARD U5 U6`, which `pcb astar` runs itself: open vias in each
exposed pad, the box as wide as the pad holds, and the pad's paste cut into
windows clear of them. JLC fills and caps vias free only on 6-20 layer
boards (POFV), so on the house's two and four an open via stays open, and
paste printed over one wicks the joint's solder down the barrel. An open
via under paste is an error in `pcb drc`, and `pcb fab` refuses it. A line
that leaves the paste as drawn names the vias in the way and the strip that
takes them off. `pcb update` reads the windows as thermal's own, not a
library redraw, and cuts them again on a part it rebuilds in place.

## A block laid out alone

Ground in a library block is a drop via per ground knot (pads within 3 mm
share one), tied by stubs: `pcb ground BOARD --drops`, before the route, so
each drop claims its space. No ground tracks and no pours; the host's pour
does the rest. "A pour is a layout decision, not a block one." `pcb nets
BOARD --final --block` grades it with ground left to the drops.

## Pictures, silk, the copper look

- Each layer at 60 px/mm: a 10 px/mm tile is too coarse to show a detour.
- `pcb silk --pins` where headers or wire pads exist. A circle and note on
  User.Comments at each spot left for hand work.
- The copper look's judge is not the builder and has no scope (power-buck-2
  was signed with its switch node winding across the board; a fresh look
  given the picture and what the circuit is named the hot loop at once).
  Its packet is the pictures, what the circuit is (from the circuit file),
  the near pairs as routed against straight, and one question: is this good
  copper for what it is? No facts or rulings reach it. A no names the worst
  thing and how it should be instead, in words, and up to two more, worst
  first; the builder picks the verbs for all of them.
- A board of two or more blocks is never looked at whole: a look per block
  (the nets wholly inside it, and of the nets that leave it the copper at
  its own parts) and the look between the blocks (the nets that leave a
  block and have no pour, the pours, the copper in no block's look; one per
  75 mm tile of a long board), each with its own pictures, hash and entry.
  A via is in every look that draws a track ending on it, so a part's stub
  to a plane is drawn with its via. `pcb review BOARD --copper` lists them
  with their states. A fix is a small loop: `pcb reroute BOARD NET ...`,
  then `pcb review BOARD --copper` again, which asks only the looks whose copper changed.
  The copper is signed only by `good: yes` with nothing worse named, on
  every look; a question is not an answer.
