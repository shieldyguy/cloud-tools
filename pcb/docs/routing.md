# Routing a placed board

The house order from a placed board to a graded one, run here or by the
`router` agent. The router is astar: `pcb astar BOARD` (the author 11/22: all
in on astar), the only router here. This is the card: a routed board, the
rules, the pours, the route, then after the route. The reasons are in
pcb/docs/routing-detail.md.

## A routed board: pcb reroute

A board that has copper is changed a few nets at a time; every other net
stays as routed. The whole route (`pcb astar BOARD`, below) is for a
board with no copper.

    pcb reroute BOARD NET ...        those nets lifted and routed again
    pcb reroute BOARD --part R5      after `pcb put` moved R5: every net on its pads
    pcb reroute BOARD --block CH1    every net on a block's parts (pcb blocks)
    pcb reroute BOARD --ties [--part U3]   only the copper at the pads astar's ties concern (a pin into its
                                     exposed pad or tab, pins side by side), lifted and laid again; the
                                     rest of each net stands

It prints each net before and after (open, length, vias), KiCad's DRC
before and after, a picture of the window, `next:` and `undo:`; under a
minute on a 540-part board. The loop: a handful of nets or a block
lifted, the result read, again. `pcb keep BOARD NAME` holds a state.

A part is moved with its copper, or a net laid again where it runs, by
astar's own move:

    pcb shift BOARD --part R5 --by DX,DY       R5 slid, mm in the board frame, Y up; --part R5,C3 moves several as one
    pcb shift BOARD --part R5 --to X,Y[,DEG]   R5 to a place; --turn DEG turns it
    pcb shift BOARD --again NET[,NET]          no part moved: those nets laid again

It runs `astar move` with the flags the board's last `pcb astar` carried
and the circuit file's taps and pairs. astar lifts the least that closes
the move: first the copper at the moved pads alone, each net cut joined
again where it was cut; where that leaves a pad open, more, and the nets
the move unsettles are laid again whole. A net that stands gives way
where a net is laid through it; a net nothing presses is not touched. It
prints astar's lines, then what pcb reroute prints, for the nets whose
copper changed; seconds on a 540-part board.
A move astar does not close leaves the board as it was, astar's lines
saying what is in the way: exit 1 for a pad left open or a part set too
near copper that stays, 4 where astar's own check faults the copper laid.
The undo is of the last call that changed the board; `pcb keep BOARD
NAME` holds a state across several.

## The rules

- A failed net or an ugly run is a placement question; nobody tries a
  second route order on the same placement. astar names what is in a
  stuck net's way (`astar: open: NET: ...`: the pad or keep-out that
  shuts a pad in, or the nets across the nearest way, with the place):
  move those parts (`pcb put`), then `pcb reroute BOARD --part REF`; or
  `pcb shift BOARD --part REF --by DX,DY`, the part moved with its
  copper. On a board open in KiCad 11, `pcb move BOARD REF X Y` moves a
  part with its copper.
- One run that is wrong on a routed board is astar's too, before any
  `pcb wire`; places are pcb's frame, each has its undo:
  `pcb scoot BOARD --part REF --by DX,DY` slides a part aside with its
  copper kept joined, `--net NET --at X,Y --by DX,DY` a stretch of one
  track, and touches no other net;
  `pcb shift` (above) moves parts and lifts what is in the way;
  `pcb free BOARD --pin REF.NUM` lifts the copper within 2 mm of a
  shut-in pad and routes that patch again;
  `pcb guide BOARD --net NET --from REF.NUM --to REF.NUM --through X,Y
  ...` lays one net through places you name, the route still astar's
  (a net joined already: `pcb strip --net NET --at X,Y` first).
  `pcb wire --path` with typed coordinates is the last
  resort and goes in the hand-work list with why none of these did it.
- No `pcb via --stitch` lattice because a look asked for one: the author's
  boards carry none (12/28). A walled-off patch of pour takes one via
  `--at`.
- KiCad's DRC is the judge, after a refill: `pcb astar` ends with it.
- `pcb drc` then prints `copper gaps`: the count of places copper stands
  under the board's minimum clearance (`min_clearance` in NAME.kicad_pro)
  from copper it does not touch, same net and different nets, on the
  refilled board. KiCad's DRC does not measure the same-net ones. The line
  is reported, not among the errors; `pcb gaps BOARD` lists the places
  (exit 1 on any), its rule in its help.
- Ground and every rail is a pour, drawn on the board before the route
  (The pours, below). The pour on the board is what says a net is
  poured: astar reads the pours and draws none.
- Every surface pad of a poured net goes to its pour by a via of its
  own; a pad is wired only where no via fits beside it (`pcb drc`'s
  `ground traced:` and `planes:` lines count those: look at a long one).
- Widths come only from the circuit file's `class` lines, by `pcb update`.
  Default is sized by the narrowest pin pitch: a seed left to choose
  takes 7.9 / 7 mil at 0.65 mm and up, 6 / 6 at 0.5 mm, 5 / 5 at 0.4 mm.
  A class line is held to the part alone: pads the clearance apart, a
  track leaving a pad straight clear of the next pad and its track; 8 / 5
  and 8 / 7 leave a 0.4 mm QFN, and how the row fans out is the router's
  (astar lays both). A route failing at a
  fine-pitch part reads the class line first. The router narrows a net further only
  where it must, and names it. A class's via is its nets' via.
- Sizes in mil; the board's files take mm. JLC floors 5 mil (0.127 mm)
  track and space; the house via and the floor are one, 0.6/0.3 mm
  (24/12 mil; a 7.9 mil drill costs +$56). The Default class is 7 / 7 mil. astar reads them where KiCad keeps
  them: the classes and minimums of NAME.kicad_pro (`pcb rules`), the
  rules of NAME.kicad_dru.

## The pours: pcb pour

    pcb pour BOARD --add GND In1.Cu                   a plane: the whole outline
    pcb pour BOARD --add +5V In2.Cu --rect X,Y,W,H    a region (mm, board frame, X,Y the bottom-left corner)
    pcb astar BOARD                                   the route, the vias to the pours among its steps

Each pour is one `pcb pour --add`: ground's, and one for each rail of the
circuit file's `power` line. No `--rect` covers the outline; with it the pour is
that rectangle, and several rails share a layer, each its own rectangle.
A pour goes on any copper layer and is drawn with 10 mil spokes on a 10
mil gap, one fill priority above the pours already there. Ground on four
layers is a plane on In1.Cu and a pour on F.Cu and on B.Cu over it; on
two layers, one pour on the side with fewer parts. `pcb look BOARD
--layer in2` shows a layer's pours.

astar routes into and across the pours and wires nothing a pour joins. A
pour over half an inner layer or more closes that layer to tracks.

A net of the power line or a ground, of three pads or more, with no pour
stops `pcb astar` before anything is laid, exit 2:

    astar: no pour on NAME.kicad_pcb for +5V: pcb pour BOARD --add +5V LAYER [--rect X,Y,W,H] draws one ...

`pcb astar BOARD --tracks +5V` routes that net as a track at its class
width.

## The route: pcb astar BOARD

    pcb astar BOARD                  every open net, in seconds; the board itself is routed

It keeps the board first (`pcb back BOARD before-astar` returns), runs
`pcb thermal` on every part whose exposed pad is on a net and has no via
yet (the pad's open vias, its paste in windows
clear of them), lays the tap runs,
states each bypass pair to astar (--bypass CAP.PAD=REF.PIN: astar lays the
track from the pin to its capacitor, and the rail's via stands at the
capacitor; with an astar that takes no --bypass pcb lays that track before
the route), gives every other near pair to astar (--near),
which lays the vias to the pours, routes, leaves astar's plan
and logs in `build/pcb/` (NAME.astar-plan.json, NAME.astar.log,
NAME.astar-thermal.log, NAME.astar-near.log, NAME.astar-via.log), refills
and prints `pcb drc`, then names every near pair that is not a short
track, read on the routed board (NAME.astar-findings.json holds the same).
`pcb astar BOARD --lay-first` lays the near runs, the cap vias and the
vias to the pours by pcb before the route instead; the paragraphs below on
the near runs and the plane vias are that order.

A placed board is routed as far as it goes. The steps before the route
stop for nothing about placement: a near run that will not lie is routed
by astar as an ordinary connection, an exposed pad no via fits in gets
none, each is named, and the route is what shows what the placement needs.

The exposed pads: the pad's net is any net (the interface's VNEG and -5VA
pads over ground pours), the vias that net's, to its pour where it has
one. A pour of another net is in no via's way; another net's pad, track
or via within the clearance is, and that via is dropped, the rest laid.
Where no spot of the box fits the pad's centre is tried. A pad no via
fits in: `astar: thermal: U31.9 (-5VA) has no via: ...`.

The near runs (--lay-first; without it only the taps are laid so, and
the bypass pairs too for an astar that takes no --bypass): every `near` and `tap` line of the circuit file as short
straight top copper (a straight, an L or one 45, at the net's class width,
never under Board Setup's minimum track or its copper-to-edge), before any
plane via; then each pin a `bypass` line names that no near or tap line
joins to its cap (not bulk, not ground), to that cap's pad or its copper.
A net with a pour on the board is a rail, as ground is: its pads reach
the pour by a via each (the plane vias below), a near line is placement
only for them, and only its bypass pair, a cap's pad and the pin a
`bypass` line gives it, is laid.
A pair with a pad on each side of the board is laid through it: one via,
the net's class size, beside one of the two pads (on a line from its
centre at 0, 45 or 90 degrees, its copper 0.15 to 1.15 mm off that pad
and 0.15 mm or more off the other, never in a pad or in the mouth of
another net's fine-pitch pin, held to what `pcb via BOARD NET --at` holds
a via) and a run from each pad to it on that pad's
side, each a straight, an L or one 45. Of the spots where that lays, the
link of least copper; it is no more than 1.5x the pair's gap and 0.2 mm,
as a run on one side, and the gap is the least copper that link could be
were the two pads alone on the board: for pads apart their straight gap
by way of the nearest such spot, for a pad over a pad out to where a via
stands clear of both and back.
A cap placed at its pin is joined to it by that line; left to
astar, a plane rail gets a via at each and no track between. Every run
that lies is laid. One that will not lie is astar's, an ordinary
connection of its net, named before the route with what stood in its way
(`astar: near: A -> B (NET) does not lie, left to the router: ...`: the
pads, a run laid before it in the pass, the edge) and in the last lines
with the copper astar gave it against its gap:

    astar: near: C124.1 -> U24.4 (AIN2N) routed by astar, not as a near run: 9.31 mm of copper through 2 via(s) for a 6.68 mm gap, 1.4x; in the near run's way: ...
    NAME.kicad_pcb: routed with findings (exit 6): 12 near run(s) left to astar, 9 routed long (over 1.5x the gap + 0.2 mm, or by no track); 1 exposed pad(s) without a via; build/pcb/NAME.astar-findings.json

Those lines are the placement's: a run astar had to take long, or through
the board, is the part to move (`pcb where BOARD REF --near PIN`). Twin
pins on one part and ground pads stay the router's and are no finding.
`--nets` and `--except` hold for the near runs too. Copper already on the
board is kept: a pair whose pads both carry copper is left as it is, and a
run only that copper blocks is the router's, named with the rest. No
circuit file or no near lines: one line, and the route goes on.
`pcb report BOARD` rule 8 runs this same pass, exposed pads first, on a
scratch copy: its list before the route is the router's list.
Then, under --lay-first or with an astar that takes no --bypass (an
`astar: order:` line says which), each bypass cap on a rail with a pour
takes its via beside its rail pad, before the pin's (the author 12/15: "the VIA should strongly prefer the
cap over the pin itself"), so power reaches the cap first; at the pin
only when nothing nearer the cap fits, said in a line.
Then the plane vias, `pcb via`'s, for every net with a pour: a via to its
pour beside each surface pad that no copper serves yet, tied to its pad by
a stub, ground's as a rail's, on any stackup: astar takes a via with no
copper to a pad as no pad's and lays the pad a track and a via of its own
(the g474's 41 ground vias, bare on four layers, 12/18: 33 left joined to
nothing, 153 vias on the board where the stubbed ones leave 111). A ground
via stands within 1.5 mm of its pad's edge. A bypass pin its
near run joins to its cap takes none: the cap's via is its via. A pad
with no room for one is the router's. No via is laid in the mouth of
another net's fine-pitch pin: the first 0.85 mm straight out of the tip of
a pin in a row under 1 mm pitch, where astar puts no via of another net
and a via laid first is fixed copper to it (the g474's U3.2, 12/18: its
ground via between the ESD chip and the USB-C's row left D+ open at
J1.A6). The pad's via stands at its next spot and a line names pad and
pin. These vias are laid by pcb under --lay-first only; without it astar
lays them, the bypass caps' too (--bypass), but for an astar that takes no
--bypass, where pcb lays the caps' vias first. `pcb via BOARD NET` by hand before
the verb lays the same vias, before the near runs, so a bypass pin then
gets a via of its own.

What astar does on the way, each said in its own lines:

- a via or a track for each pad of a poured net the steps above left
  without a via;
- a differential pair side by side on its pads' layer (`astar: pair:
  ...` says laid, or routed as two nets and why); the near runs leave a
  pair's nets alone, since astar pairs only nets with no track yet;
- copper already on the board is kept and never lifted: run it again
  after a change and it routes what is open.

The verb's exit, the first that holds: astar's own when not 0 (1 nets
open: the `open:` lines, then placement; 3 a stub at a pad narrower than
its net under `--strict`; 5 joined, and KiCad will fault what astar could
not help: `astar: NOT HELD TO:` a rule it did not read, `astar: SHORT:` a
short the board came with); 6 every net joined, and a near run was left to
astar or an exposed pad has no via (the last lines name each); else the
DRC's, 0 a clean route. On 2 (the board could not be read, or a net has no
pour) or 4 (astar's check faults its own plan) the board is left as it
was. Before the route the verb stops only for what it cannot route at all:
no board, no astar binary, a power net or ground with no pour, a circuit
file it cannot read. Flags go through as they are (`astar`
alone lists them): `--tracks NET` routes a power net or a ground with no
pour as a track, `--skip pairs` routes
pairs as two nets, `--nets 'A,B*'` routes some nets only, `--seconds N`
bounds a big board.

Not there yet, so by hand or not at all: length matching, a pair that
changes layer.
astar's own list is its README, "What it does not do yet".

A converter's twin pins (two for the inductor, two for the output) come out
tied by thin zigzags: lay that stage first with `pcb wire --path`, wide from
each pin pair to its part, and astar keeps it and routes the rest (dock-h503).

A via where you want one: `pcb via BOARD NET --at X,Y ...`, after the
route, for more ways down under a heavy current (a battery's return, a
converter's caps). Each is held to the clearances, holes and edge and must
join the net on two layers, or none is laid and the nearest spot that fits
is named. `--stitch MM` is a lattice over the whole board, wanted rarely: a
via beside every plane pad already does that work.

## After the route

`pcb astar` ends with `pcb drc` printed.

1. The grade, on the last board, nothing changed after it: `pcb drc
   BOARD`. Done: astar's exit 0 (6 is a routed board with its near runs or
   exposed pads to read first), 0 unconnected, 0 errors but those named
   and accepted (courtyard, silk), "taps: N kept" or "none", the `ground
   traced:` and `planes:` lines read and any long run looked at. Clean
   copper that is ugly is still a placement finding. astar's copper needs
   no `pcb cleanup`; the verb is for copper drawn by hand or imported.
2. A net left open is placement: astar's `open:` lines say what is in its
   way and where. Move the parts named, then `pcb reroute`; do not reorder
   the route. Check: every open net has a cause named.
3. Pictures: `pcb look BOARD --px 60` (the board as made, silk in), then
   `--layer top` and every other layer alone with its pours, at 60 px/mm;
   the lines each look prints are the next looks, run them when something
   is hidden.
4. A board routed as a copy goes onto the project board when clean: `pcb
   keep PROJECT.kicad_pcb before-routed`, then the copy's `.kicad_pcb`
   over it, its `.kicad_pro` and `.kicad_dru` with it (they carry the
   floors); `pcb drc` reads as the copy did.
5. Silk: `pcb silk BOARD --pins all`, `pcb silk BOARD --all`; labels
   never resized or hidden; a spot left for hand work circled on
   User.Comments.
6. The copper look: `pcb review BOARD --copper`, then file the answer with
   `pcb review BOARD --copper --from FILE`: a judge with
   no scope. A no names the worst thing and up to two more;
   the builder picks the verbs. Signed only by `good: yes` with
   nothing worse named; the router never files an answer. A board of
   two or more blocks is looked at a block at a time and between the
   blocks (`pcb review BOARD --copper` lists the looks); after nets are
   re-laid, only the looks whose copper changed are asked again.

`pcb nets AFTER --since BEFORE` judges one change by itself: a short
fails it, and a net joined before and open after is named.

The board's floors, which `pcb rules` and `pcb seed` write into
NAME.kicad_pro, in mm:

    track_width  = 0.127
    clearance    = 0.127
    via_diameter = 0.6
    via_drill    = 0.3
