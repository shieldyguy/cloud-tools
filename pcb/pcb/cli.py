# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb VERB BOARD — from a reviewed schematic to a placed and routed board, laid out the house way: clean, simple, easy

A design is its circuit file and its layout; the board file is a
rendering of them, seeded from the sheet, and the intent that places it
(near, tap, class, tuck lines) lives in the circuit file beside the
sheet. Every verb here reads and writes NAME.kicad_pcb.

A whole board goes by its stage docs:
placement by sections (pcb/docs/sections.md), the route in order
(pcb/docs/routing.md). A single job (one part moved, one net, a look)
does not: `pcb VERB --help` is the verb's manual. A question with no
verb here is a verb to add, not a pcbnew one-off. Every verb that writes
first copies the board to build/pcb/BOARD.before-VERB.kicad_pcb and ends
with its next: line.

Copper sizes are in mil, printed and typed: track widths,
clearances, gaps and standoffs, vias (24/12 mil), spokes, necks; a flag's
bare number is mil and `0.2mm` still reads as mm. Positions, part and pad
sizes, pitch and moves stay in mm. The board file is KiCad's, in mm.

Start a board
    seed      NAME.kicad_sch               the board beside the sheet, pads named, the circuit's classes as net classes
    update    NAME.kicad_sch               the sheet's changes onto the board; placed parts and tracks untouched
    rules     BOARD [--template T]         the house design rules into the project, then the DRC
    layers    BOARD 4                      a 2-layer board to 4 in place
    outline   --rect W H | --ears | --holes | --notch | --fit | --grow | --chamfer   the edge, the ears, the holes

Ask the board (writes nothing)
    info      BOARD                        size, layers, parts, nets; OFF BOARD and OVERLAP lines
    look      BOARD [REF|WINDOW] [--layer] [--preview] [--blocks]   the picture; after every move
    near      BOARD REF.PIN | X,Y | A B    gaps in mil to everything near; does a via fit; what a straight run hits
    egress    BOARD [REF ...] [--json]     every pin of every part with a row of pins: its straight lane out clear, or blocked by what
    where     BOARD REF [--near REF.PIN]   every clear spot a part fits, ranked by ratline; or a via's nearest spots
    heat      BOARD loads.txt              the temperature rise from each part's watts, a map
    current   BOARD --in A --out B --through X:Y,... [--freq HZ]   a hot loop bad, good or great: its L (copper and whole loop), drop, a map
              BOARD --refill --all         every loop the circuit file's bypass and near lines name, on the whole board: the table, the couplings, the picture
    coupling  BOARD [--quick|--long] [--band audio|wide|emi] [--cap] [--cut ...] [--against OTHER.json]   what talks to what through the copper: every current path against every other across frequency; each stated listener against its limit; a page to explore
              --compare A.json B.json      two runs side by side: the same listeners and pairs, what got quieter and louder
    diff      A.kicad_pcb B.kicad_pcb      what changed between two saves
    drc       BOARD                        KiCad's DRC, errors by kind; then the count of copper gaps under the board's minimum, any nets, reported
    gaps      BOARD [--min MM] [--json]    copper closer to copper than the board's minimum without touching, same net or not: what a fab's gerber check rejects and KiCad's DRC passes
    report    BOARD [--json]               the placement against the style rules: a line per miss with its move, a total to compare
    nets      BOARD                        per net: complete, incomplete, shorted, dangling, unrouted
    widths    BOARD [NET ...]              track length per net and width; thin runs flagged
    odd       BOARD [--kind K] [--against OTHER] [--json]   where the copper is drawn strangely, by kind, each place with its net, layer and X,Y: a curl, a jog, a detour, a dead end; two routes side by side, kind by kind
    blocks    BOARD                        the block map (KiCad groups) read back; --group NAME REF ... makes one
    pull      --live BOARD [--write]        the open KiCad 11 editor against the file, every kind (poses, copper, zones, outline, graphics, text, groups): what differs; --write takes the window's into the file
    highlight BOARD [NET...]                nets lit in the open KiCad 11 editor (and its schematic, by cross-probe); none clears
    select    BOARD [REF.PAD|REF|via:NET...]  those pads, parts and vias selected in the open KiCad 11 editor, alone; none clears
    selected  BOARD                         what the open KiCad 11 editor has selected: references, the nets of selected pads and tracks

Place
    put       BOARD "put J1 X Y DEG; move R5 2 0; rot C3 180; side J2 top; lock J1"   move parts and blocks; mm, degrees CCW, Y up
              BOARD --lines [FILE]          the circuit file's put lines, a block's record, replayed in order; FILE a draft's
              BOARD "C3.1 against U2.1 along, C3.2 toward U2.2"   a pad set against a pad, the pose in words, no degrees
              BOARD "U2.1 beside J1.B7, U2.3 toward J1.B6"   a part beside a part, body along the edge, U2.1 level with J1.B7; `end`: past the row's end
    propose   BOARD ROOT|--block NAME|--blocks   two or three drafts about ROOT, one block, or every block in turn, as put lines, scored, pictured; draft 1 taken (--no-take: nothing moves)
    tuck      BOARD U1 [--gap MIL]         the earlier one-block search for satellites; a board is placed by propose
    stamp     BOARD BLOCK --block NAME     a library block put down: its put lines replayed about the root, else its routed copy as drawn; its copper
    harvest   DONOR BLOCK --block NAME     a routed copy of a block cut out as the block's own board, for stamp
    keep      BOARD [NAME]                 save this state under a name
    back      BOARD NAME                   the board back to a kept state (before-propose, before-put, a name of yours)
    live      BOARD [--save]                the open KiCad 11 editor made to match the file, every kind, by diff, one undo step; stops before overwriting an edit made in the window
    move      BOARD REF X Y [--rot DEG]     one part moved in the open KiCad 11 editor: KiCad's router drags it with shove in a window, else its tracks bent after it and broken copper routed again by astar; DRC-gated, one commit; with --part, --again or another of pcb shift's flags in place of REF X Y, pcb shift on the file

Copper before the route
    pour      BOARD --add NET LAYER [--rect X,Y,W,H]   first: ground's pour and each rail's, drawn; no --rect a plane, with it a region (several nets share a layer)
    via       BOARD GND +3V3               a via to its pour beside every pad of each net; pcb astar lays these itself, after the near runs
    thermal   BOARD U5                     open vias in an exposed pad, its paste windowed off them
    fanout    BOARD U1                     a stub and a via off every pin that must change layer
    wire      BOARD --near [--easy]        every near and tap line of the circuit file laid first
    bus       BOARD +3V3 [--layer F.Cu]    a supply as one bus with a drop per pin; never one that splits another net's pour
    ground    BOARD                        a via beside every ground pad and a pour per layer; --stitch after the route
    pour      BOARD --fit | --spokes | --remove | --priority   a pour refit, taken off, ranked; --spokes is the rule on every board
    keepout   BOARD --add | --lane | --grow | --taps | --strip   rule areas; --taps keeps each poured net off its tap pins and their runs; --strip takes the route's fences off at the end

The route
    astar     BOARD [ASTAR FLAGS]        the first route, of a board with no copper: the exposed pads' vias, the near runs, astar, the house router, then KiCad's refill and the DRC; a placed board is routed as far as it goes, and a near run left to astar or an exposed pad without a via is named last (exit 6); seconds (routing.md).
                                           It routes into the pours on the board and draws none: a rail or ground with no pour is refused, pcb pour --add named
    reroute   BOARD NET ... | --part REF | --block NAME   a routed board: those nets lifted and routed again, the rest kept; per net open, length and vias before and after, the DRC, a picture; under a minute
    shift     BOARD --part REF --by DX,DY | --to X,Y[,DEG] | --turn DEG | --again NET   a routed board: a part moved with its copper, or nets laid again, by astar move, which lifts the least copper that closes the move (the copper at the moved pads first; more where that leaves a pad open); per net before and after, the DRC of the window, a picture; seconds
    wire      BOARD "U1.3 R2.1" [--hv|--through]   one trace by hand
    scoot     BOARD --part REF --by DX,DY | --net NET --at X,Y[@LAYER] --by DX,DY   a routed board: a part, or a stretch of one track, slid aside with its copper kept joined, no other net touched, by astar scoot; seconds
    free      BOARD [--pin REF.NUM,...]    a shut-in pad: the copper within 2 mm lifted, whichever net's, and that patch routed again with the pad's net in it, by astar free
    guide     BOARD --net NET --from REF.NUM --to REF.NUM --through X,Y ...   one net laid through places you name, the way between them astar's, by astar guide; before any pcb wire --path

Copper after the route
    reroute   BOARD NET ... | --part REF | --block NAME   a net that is long, open or wrong, a part that moved, a block's copper: lifted and routed again, the rest of the board kept (the route's verb, above)
    shift     BOARD --part REF --by DX,DY | --again NET   a part to move on the routed board, a net to lay again where it runs: astar's move, the least copper that closes it lifted (the route's verb, above)
    cleanup   BOARD                        hand-drawn or imported copper: collinear joints, staircases and detours out, ends on their anchors, squared to 0/45/90; refused on a board pcb astar routed (its copper needs none)
    strip     BOARD [--net N | --at X,Y | --pours | --keep BLOCK]   copper off, parts untouched
    refill    BOARD [--force]               KiCad fills every pour and saves the board filled; refused while KiCad has it open

Look and sign
    review    BOARD [--copper] [--fact TEXT]   the packet the layout agent reads; `--from FILE` files the answer and signs
    render    BOARD [--size WxH] [--fitted]  KiCad's own render, silk and all; 3D models where the footprints have them
    models    BOARD MAP [--write]          every footprint its 3D model from a map file; only (model ...) lines change
    envelope  BOARD | ASSY.step [--flat]   the board and each part's block as one solid STEP to 3D print: a fit check in the hand

The parts library (the parts repo's kicad/, ${PARTS_LIB})
    repoint   DESIGN [--dry-run] [--report CSV]   a design off its own PARTS.pretty/PARTS.3dshapes onto the shared library: model prefixes,
                                           each part its own footprint, the lib tables; a local STEP unlike the shared one stops it
    package   DESIGN [--dry-run]           the inverse: every footprint and STEP the boards use copied in, ${KIPRJMOD} paths, proved without PARTS_LIB

Order
    silk      BOARD --pins all | --all | --name NAME   a block's labels with the block, a header's pin names with the header, the board's name; the placement look waits for a label not clear
    fab       BOARD [--dnp J1]             fab/: gerbers, BOM, CPL, render, order notes; refused until placement and copper are signed and DRC passes, no pad unrouted

Gone (git keeps them, the page's tried-and-retired table says why): autoroute, krt, ready,
blockers, unblock, unloop, fiducials, holes, corners, settle, nudge, section, pack, recipe.
"""
from __future__ import annotations

MANUAL = """
    pcb tuck BOARD ANCHOR                 any group of parts, placed from the circuit file's `near` lines, then pin by pin; a stamped block too
    pcb stamp BOARD BLOCK --block NAME    a saved block layout put down as drawn, placement and copper

    pcb seed NAME.kicad_sch                NAME.kicad_pcb beside the sheet from KiCad's netlist and sch's footprints; DRC with schematic parity; KiCad's render.
                                           Each pad carries its pin's name and type, the type from the part's pins.md where it has one, else the symbol's;
                                           the circuit file's `class` lines go into the .kicad_pro as net classes and patterns
    pcb update NAME.kicad_sch [--remove] [--swap]   the sheet's changes onto the board beside it, every placed part and track untouched: pad nets follow the sheet, new parts park beside their block at the best clear spot `where` finds, or in an island below the outline; a part gone from the sheet is reported, --remove takes it off with the copper that strands and nothing that was hanging before;
                                           --swap [REF...] takes every part (or the refs named) whose footprint differs from the sheet's, or whose footprint of the same name the library has redrawn (pads or 3D model moved: `parts origin`): the new footprint where the old one stood, same place, turn and side, tracks untouched (a pad off its track shows in DRC); the refusal without it names each one;
                                           pad pin names and types and the circuit's net classes refreshed as seed writes them
                                           the gate is the change's: a staged build reaches the board once every tile it touched is signed, promoted
                                           here; open tiles it did not touch are printed under OPEN TILES and do not block; a path into build/sch is refused
    pcb outline --rect 92 45 --into BOARD  a plain W x H mm rectangle from (0, 0), in place
    pcb outline --fit [MARGIN] --into BOARD   one closed rectangle round every part's courtyard where the parts stand, the loose edges replaced
    pcb outline --grow right 42 --into BOARD   the right edge 42 mm out; parts, tracks and pours stay; top and bottom are the page's
    pcb outline --notch J4 50 30 --side top --radius 1.5 --into BOARD   a notch that reaches the edge's end: a bite out of the corner, one wall, the floor out to the next edge (a link board corner's cutout)
    pcb outline --notch SW1 5.1 1.65 --into BOARD [--radius 0.5]   a 5.1 x 1.65 mm notch into the edge under SW1's origin, inner corners rounded: a mid-mount part's body drops into it
    pcb outline --notch U1 38.227 11.53 --chamfer 2 --into BOARD   the same with all four corners at 45 degrees, W wall to wall: Micro J's cutout over its keybed header
    pcb outline --notch J1 22 12 --radius 2 --mouth 2 --into BOARD   the outside corners rounded too, where the walls meet the edge: the eurorack power cutout
    pcb outline --slot X1 Y1 X2 Y2 --width 1 --into BOARD   a routed slot through the board, X1,Y1 to X2,Y2 its centre line (board frame, Y up), round ends: a part cut off thermally (a sensor from its regulator)
    pcb outline --snap [0.05] --into BOARD  each Edge.Cuts line end within that many mm of another edge's end moved onto it, so the outline closes
    pcb outline --ears right left@end left@19.55+2.75 --into BOARD [--screw M3]   a mounting tab and hole per SPEC on a rectangular board, Keys Mini's: SIDE is both corners,
    pcb outline --holes all --into BOARD [--screw M3] [--inset 4]   an M3 MountingHole inside each corner (tl tr bl br, or all), its centre --inset mm
                                           from both edges, the outline untouched; refused within 3 mm of a keepout, within the hole's own courtyard radius (M3: 3.45) of a part's courtyard, or a head within 1 mm of a pad.
                                           holes inside the outline for a board that takes a push; mounting is a choice per board: ears for a board in an enclosure, on the sides that are not its panel edge
    pcb outline --holes none --into BOARD    every corner hole off again, the outline as it was; then --ears, then the layout review
    pcb outline --ears none --into BOARD     the ears off: holes gone, the outline back to its body rectangle, a pour grown over the tabs back on it;
                                           then every ear in one --ears on the other sides, then the layout review (dsp-g474)
    pcb outline --round 1.5 --into BOARD     the outline's outer corners rounded at 1.5 mm, a rectangle's or a notched board's (JMG4's panel board: every corner the notch's own radius)
    pcb outline --chamfer concentric --into BOARD   the rectangle's corners cut at 45 degrees past the corner holes, each hole as far from the
                                           diagonal as from its edges (leg = inset x (2 - sqrt 2) = 2.34 at 4 mm): the house style for a board on corner
                                           holes; --chamfer 8 for a plain 8 mm leg. Refused on a diagonal that reaches a hole's courtyard; copper a
                                           cut corner reaches shows in DRC
                                           SIDE@POS mm from the edge's lower or left end to the tab's centre, @start and @end flush with that corner;
                                           +OUT lengthens the tab OUT mm, the hole tab/2 + OUT off the edge;
                                           a pour that filled the rectangle fills the tabs; refused on a hole within 3 mm of a keepout or within its own courtyard radius of a part's courtyard,
                                           or a screw head within 1 mm of a top-side pad, with the +OUT that clears it
    pcb pour BOARD --fit main_gnd          the pour named main_gnd redrawn as the outline's rectangle, its old fill dropped for KiCad to refill
    pcb silk BOARD R3 C8 | --all           those reference labels beside their parts, 40 mil (1.016 mm) Helvetica, the rest untouched: off pads, untented vias,
                                           every silk, other courtyards and holes, 0.5 mm in, nearer their own part than any other; above, below, left, right,
                                           slid, then the corners. A label with no such spot goes to the nearest clear spot within 8 mm, off pads and other silk
                                           (one left on copper came out clipped at JLC); only with none in reach does it stay, circled on
                                           User.Comments with what blocked each side: the verb never fails on it; the placement look waits for it (before the route its part moves; after, a hand nudge).
                                           --all: every label, then the name; an outline on a pad is named, not cut (move the part). No pin names (--pins does those). A block's labels go down with the block
                                           (the placement look is refused while a shown label is not clear: review refused: silk first); --all and --crowded once more after the route;
                                           on a board laid out by hand, only the labels named
    pcb silk BOARD --trim                  every part's outline silk cut back 0.1 mm (the label placer's CLEAR) off each other part's pad mask opening,
                                           on the board only, the library untouched, no part moved: "C22: 2 arcs, 1 line trimmed off U7.13, U7.14".
                                           Silk over its own pads is the library's fault: cut only where it prints on the pad, and said so
                                           (fix the footprint in ~/parts, then --redraw). --all does this first. Outline over outline is left
    pcb silk BOARD --retext "ACME control board REV A" "REV A"   every free text reading the first made to read the second, same spot, size, face and side; "" takes it off
    pcb silk BOARD --redraw CN1 J2         those parts' silk and fab drawing from the library (the design's copy first), pads, texts and courtyard untouched: a pin-1 mark onto a routed board, no swap
    pcb silk BOARD --reface                every silk text but the labels in Helvetica at its own size: pin names and wire words written
    pcb silk BOARD --pins J1 J3 --clear    those headers' pin names off again, nothing written: a header the step could not name whole
    pcb silk BOARD --pins J1 --side bottom  the names on B.SilkS, mirrored, judged against the back alone: a through-hole header crowded on
                                           top by parts is open underneath (client control board); --clear --side bottom takes them off
    pcb silk BOARD --pins J1 J2 | all      each header pin's net name beside its pad, Helvetica 1.0 mm, on the side toward the parts; a pin
                                           with no clear spot is named with what blocks it and the band the header needs; the rest are written
                                           and the verb goes on (make the band when the header is put; after the route a pin name left over does not stop the board)
    pcb silk BOARD --name "ADS1115"        the board's name on the front silk, same face, 1.27 mm, in the roomiest clear spot near the centre or the
                                           bottom edge; a rerun replaces it; no text: the chip's MPN; no labels move
    pcb report BOARD [--json]              the placement against the style rules (pcb/docs/style.md): per part, a line per rule it misses with
                                           the measurement and the move that clears it; counts per rule and a total, lower is better. Writes nothing
    pcb review BOARD [--fact TEXT]         the look for a placement, before the copper: the packet the `layout` agent reads (picture, outline,
                                           `board NAME HASH`); `--from FILE` files the answer, and only a filed answer signs
    pcb review BOARD --copper [--fact TEXT]   the look for the copper, after the route: the board plain, each layer alone with its pours, and KiCad's render of the top,
                                           `copper NAME HASH silk HASH`; a silk change never stales it. Refused on an unsigned placement.
                                           A board of two or more blocks is looked at a block at a time and between the blocks, never whole:
                                           this lists the looks, each with its state and hash; the copper is signed when every look is
    pcb review BOARD --copper --look ID    one look's packet: a block's crops at 60 px/mm drawing only its own copper, or the copper between
                                           the blocks; `copper NAME HASH silk HASH look ID`. Copper re-laid in one block leaves the other looks signed
                                           A round is signed only by a yes (tight: yes / good: yes) and nothing to move; a question is not a move.
    pcb accept BOARD [--copper] --words "..."   the author accepts the placement (or the copper) as it is, over the layout agent's open answer;
                                           his words are the record, the agent's answer is kept, and a change goes back to the agent
                                           fab refuses a board without both signed (--unreviewed orders it anyway)
                                           and a board KiCad's DRC does not pass, an unrouted pad first (--unclean makes the set anyway, marked NOT CLEAN)
    pcb envelope BOARD [-o OUT.step] [--flat] [--gap 2.54]   one solid to 3D print: the board with its edge and open holes, and each part as a
                                           plain block as tall as the part, wrapped tight around it seen straight down (no cavities, no pins, nothing
                                           inside); a through-hole part's pins under the board are one bar as deep as they hang, left out by --flat
                                           so the print lies flat. About 10 s; needs gmsh and shapely (the [envelope] extra).
                                           A notch in one part narrower than --gap is filled and pieces of it nearer than that are one block.
                                           A hole a part reaches into is filled, every other hole is open. Default build/pcb/NAME-envelope.step.
                                           pcb envelope ASSY.step [--body NAME] does the same from any STEP with a board body in it
    pcb render BOARD [--side bottom] [-o PNG]   KiCad's own render through kicad-cli, the board as made, solder mask and all;
                                           default build/pcb/tiles/render-top.png
    pcb fab BOARD [--dnp J1] [--sub U1_FC=AO3401A]   JLC's upload set in fab/, named for the design folder of DESIGN/kicad/BOARD (2026-10-08-microj-body_gerbers.zip, _bom.csv, _cpl.csv), for the board file's name elsewhere; from the board's part numbers. Labels ship as placed;
                                           the pours are filled on a copy before the plot, and a pour that fills to nothing refuses the set;
                                           --sub swaps a part number in the BOM by ref, panel tag prefix (U1_FC: the FC boards' U1) or bare ref (every board's U1): one panel, two sensitivities
    pcb pour BOARD --add GND In1.Cu        ground's plane: a GND pour over the whole outline. Ground and every rail gets its pour this way before the route;
                                           astar routes into the pours on the board, wires nothing a pour joins, and draws none. --fit NAME and --rect work on an inner layer the same
    pcb pour BOARD --add +5V In2.Cu --rect 9.5,-48.8,62,9.5   a rail's pour over that rectangle, a region: several rails share a layer, each its own rectangle,
                                           one priority above the pours already there. Then pcb astar BOARD
    pcb pour BOARD --spokes                the house rule on every pour (fab refuses a solid pour): pads on 10 mil spokes across a 10 mil gap, a cross not an X, 7.9 mil (0.2 mm) clearance at least, islands removed; vias stay solid; --add lays them that way
                                           an imported board's old fill (CADSTAR's painted planes, a hand-written fill) is no reference: --spokes, KiCad refills,
                                           and the board is judged by connectivity, DRC, islands and the picture; a pad is not clipped round a stale pour
    pcb pour BOARD --spokes --spoke-width 40 --nets BUS [--pads J1.1 J2.4]   wider spokes (mil) on the pours that carry amps, and on those pads wherever they meet a pour (OnBoard hub: 4 x 10 mil at 2 oz is ~8 A)
    pcb pour BOARD --keepout H4 H5 --margin 1.5   no pour within 1.5 mm past each part's pads, every layer; touch electrodes
    pcb pour BOARD --min-width 8          every pour under 8 mil minimum width raised to it, fills dropped: a 4 mil pour fills necks DRC calls too narrow
    pcb pour BOARD --remove GND            every GND pour off, keepouts and copper kept: ground vias laid against a pour, then ground traced by the router before the pour returns
    pcb keepout BOARD --add B.Cu --rect X,Y,W,H [--forbid tracks,vias] [--name N]   a rule area the pour fills and no track or via enters; board frame, (X, Y) the bottom-left corner
    pcb keepout BOARD --add B.Cu --lane X1,Y1 X2,Y2 --width 60   the same as a straight lane between two points: a ground highway under a dense block, 60 mil wide
    pcb keepout BOARD --grow 2 [--to-edge] [--name N]   an existing keepout grown, the side facing the board edge run out to it: an antenna's clear area
                                           every keepout call overwrites the one before-keepout copy: undo goes back one call; pcb keep BOARD NAME before a second
    pcb keepout BOARD --strip [NAME]      every fence (tracks/vias only) off the board, or every keepout named NAME: the route's scaffold, after the last route
    pcb info BOARD                         size, layers, parts per side, nets, unconnected pads, traces; OFF BOARD and OVERLAP lines
    pcb diff A.kicad_pcb B.kicad_pcb       what changed from A to B: parts added, gone and moved, tracks and vias per net, the block map. Writes nothing
    pcb live BOARD [--save] [--socket URL] [--take-window | --force]   the open KiCad 11 PCB editor made to match the file through
                                           the API door, for every kind a board holds: footprint poses (a side change by KiCad's own flip), tracks,
                                           arcs, vias, zones and rule areas (outline, net, layers, priority, pad connection, clearances, thermal
                                           spokes, islands, hatch; the fill is KiCad's, refilled after), the Edge.Cuts outline and every graphic on
                                           every layer, text, text boxes, dimensions, groups. By diff, keyed on uuid (a footprint on its reference),
                                           then on content: what the window lacks is created, what the file lacks deleted, what differs updated; one
                                           commit named `pcb live`, so one Edit > Undo takes it all back; a second run is a no-op and says so. Two
                                           writers: where the window holds an edit the file does not (read against what pcb live last left there,
                                           build/pcb/live/NAME.synced.kicad_pcb, and KiCad's unsaved flag) it stops and lists them; --take-window
                                           writes those into the file first, --force overwrites them. After the commit the window is read back
                                           and every item compared; counts per kind, what the API cannot carry (cannot: and not carried: lines,
                                           pcb/docs/live.md), the JSON at build/pcb/live/NAME.live.json. Unsaved there; --save has KiCad write
                                           BOARD in the 11 format. --socket: the window is ipc:///tmp/kicad/api.sock, a headless
                                           `kicad-cli api-server --socket /tmp/k11.sock BOARD` is ipc:///tmp/k11.sock
    pcb move BOARD REF X Y [--rot DEG] [--save] [--socket URL] [--relay]   REF moved in the open KiCad 11 PCB editor to X Y (mm, board
                                           frame, Y up, like put), turned to DEG if given, with its copper, as one commit (Edit > Undo; the pour
                                           refill after is a second step). In a window whose pin has patch 0002 KiCad's router drags it, as its D
                                           key does: the part's tracks follow, another net's line under a moved pad is walked around the pads and
                                           what the tracks hit is shoved aside; KiCad's DRC on a saved copy then undoes a result with a new error
                                           or an open net. The router turns nothing, so a --rot that changes the turn, a headless editor, a pin
                                           without the patch, --relay, or a shove the router cannot clear goes by the relay: each track off a pad
                                           is bent after it at 45/90 when the bend clears; a via in a pad goes with it; a pour's stitching via the
                                           part lands on steps aside; what still breaks is taken up back to the next via, pad or branch, at most
                                           the pad's travel plus 1 mm, and astar routes those nets again on a copy, keeping every other
                                           track, each run at its net's class width; KiCad's DRC takes off tails left hanging, and a new error or dangling item
                                           refuses the move with the editor untouched. The path line says which ran. Refused also: a locked part,
                                           a pad landing on another part's pad, a net astar cannot finish. Unsaved by default; --save has KiCad
                                           write BOARD (11 format). The copies are in build/pcb/move/: the editor before, the shoved or relaid
                                           try, the window after. With --relay, or no PCB editor on the socket, the relay runs on the file
                                           alone: --save writes the relaid copy over BOARD (the file before kept in build/pcb/move/), else BOARD is untouched
    pcb pull --live BOARD [--write] [--socket URL]   the open KiCad 11 editor, saved or not, against the file, every kind pcb live
                                           carries: each footprint whose pose differs (from, to) and the `pcb put` line for it, one line per track,
                                           via, zone, graphic, text or group that differs (the window's value, the file's in brackets) or that only
                                           one side has, counts per kind, the selection (click a part and say "near this"), the JSON at
                                           build/pcb/live/NAME.pull.json. Writes nothing; --write takes the window's items into the file by the
                                           house writer (a differing node replaced by the window's, one only the window has added, one only the
                                           file has taken out, poses by put), the file's own version line kept so 10.0.6 still opens it; the
                                           file before at build/pcb/live/NAME.before-pull.kicad_pcb
    pcb selected BOARD [--socket URL]      the open editor's selection alone, the same lines; headless there is none
    pcb look BOARD                         the whole board as it will look, fitted to 2000 px: copper top and bottom, vias, the silk, open connections
    pcb look BOARD U1 [--px 20]            U1 and its neighbourhood at 20 px/mm
    pcb look BOARD U1 --hide silk          the same window another way, to its own file: --show pours,in1,in2,courtyards,keepouts,numbers,
                                           --hide silk,refs,top,bottom,vias,ratlines, combined freely; each look prints its next ones
    pcb look BOARD 20,-90,60,30            a window: x, y, width, height in mm, board frame like put: (x, y) its bottom-left corner, KiCad's Y negated
    pcb look BOARD SW1 --layer top         that layer alone with its pours, the other side's pads and parts ghosted, net names on tracks, mm ticks;
                                           --layer in1 | in2 a 4-layer board's inner copper, only through pads its own
    pcb look BOARD U24 --lit U24.13,AIN4P  those nets alone in colour, a pad meaning its net: tracks, vias, pads, shown pours, one strong colour
                                           a net and a key; everything else grey, the bottom's copper of a lit net pale; to follow one trace end to end
    pcb near BOARD SW1.1 | X,Y | A B       gaps in mil to everything near a pad, part or point; via fit and the nearest spot; what a straight run hits
    pcb near BOARD C3.2 --via              two or three spots a via of the board's size fits beside the pad, outboard (away from C3's nearest neighbour), nearest first
    pcb egress BOARD [REF ...] [--json]    every pin of every part of 3+ pads, used or not: its own lane, tip straight out at the pad's width, clear to open space or BLOCKED by REF.PIN / track NET at D mil; exit 1 when one is blocked
    pcb look BOARD --blocks                each block one colour, boxed and named
    pcb look BOARD --egress                each pin's lane from its tip, green clear, red blocked; the count printed
    pcb look BOARD J3 --preview            J3's footprint alone at 0/90/180/270 with pin numbers and courtyard, the sides its body extends past the pads marked
    pcb look ... -o out.svg                where to write; default build/pcb/tiles/look-<what>.svg (+ .png when rsvg-convert is here); -o out.png a 2000 px PNG
    pcb put BOARD "put J1 60 130 90 bottom; move RV1 0 -5; rot C3 180; side J2 top"   move parts; mm, degrees CCW, Y up
    pcb put BOARD "move MCU 20 5"          a block (build/pcb/blocks.json) moves as one rigid group, its copper with it
    pcb put BOARD "move J3 J4 HP SUSTAIN 40 0"   any selection of parts and blocks, one displacement. Copper follows on the moved pads' own nets only:
                                           what reaches no part that stayed moves whole; otherwise a pad's stubs and the via at their end go,
                                           and each track left hanging is named (DANGLES), not dropped. Never a via of another net or one merely near
    pcb put BOARD "drag 167.9 -115.1 42 0"   the copper joint there, a via and the track ends on it, moved; board frame, so KiCad's Y negated
    pcb put BOARD "lock J1; unlock J2"     KiCad's lock, for when one is wanted; tuck holds connectors without it
    pcb put BOARD "lock net HORN_HI"       every track and via of the net locked, KiCad's lock: pcb cleanup leaves them; pcb astar still routes what the net lacks
    pcb put BOARD "C3.1 against U2.1 along, C3.2 toward U2.2"   C3.1 faces U2.1 at the gap, level, along the row, C3.2 toward U2.2 (or up/down/left/right; `gap 30` in mil); no degrees
    pcb put BOARD "U2.1 beside J1.B7, U2.3 toward J1.B6"   U2 alongside J1's edge, body parallel to it, U2.1 level with J1.B7, pad edge to pad edge
    pcb put BOARD "R3.1 beside U2.3 end"   R3 past the end of U2.3's row, beside U2's side, R3.1 level with U2.3. Gap the anchor row's standoff: 100 mil off a fine-pitch row, 60 off a coarse one, 19.7 mil (0.5 mm) off a part with no row
    pcb put ... (the legaliser)            no spot is refused for landing on something: a part asked onto a courtyard, another net's pads
                                           or inside a row's standoff takes the nearest legal spot, the pose as asked, nothing else moved:
                                           `against` slides out along the pin's axis, `beside` along the edge and out (and to the other side
                                           of a two-pad anchor's end), a plain put or move to the nearest spot; the line says the gap it took
                                           and the chain that bound it, `C3 0.75 mm out instead of 0.50 mm (U2's courtyard)`, and when no spot
                                           keeps the relation, which it dropped (`not level: R2 is in the way`). Refused still: a line put
                                           cannot read, a part or pad that is not there, a locked part, a put wholly off the outline, and a spot
                                           no shift within 5 mm clears (the nearest said). A part a later command of the line moves again is
                                           placed by that command: the line's end state is the test
    pcb put ... --nudge                    a no-op kept for old lines
    pcb put ... --look                     the line's close crops drawn in the same run (tiles/look-put-N.png). Without it put draws nothing:
                                           it prints its checks, the window of what moved, and in next: the `pcb look` line that draws that window
    pcb put ... --force                    write the line as asked, no legalising (a line the designer wants illegal; a hot loop under the
                                           standoff is `gap MIL`, not --force), or a `put` wholly off the outline (Y is negative
                                           inside; `move REF DX DY` stages a part off the board on purpose). A staged block (seed's
                                           placeholder outline, or the rest of the part's block already off it) takes a put off the outline
                                           without --force
    pcb put BOARD --lines                  the circuit file's put lines, the block's record, replayed in order: `put ROOT` first, standing where
                                           it stands, then each line as pcb put takes it; the first refused line stops it, named. Every line
                                           put accepts is appended to build/pcb/BOARD.puts, the transcript to curate into the circuit file
    pcb tuck BOARD U1 [--gap 60]           the other parts of U1's block in against the pins they serve, --gap mil off U1, wired; any part can anchor.
                                           The circuit file's `near REF.PIN REF.PIN ...` lines go first, in the order written: those pads sit together
                                           (a switcher's ground knot, a cap on the pin it serves) as a chain: each named pad within 3 mm of its
                                           nearest partner already down on the line, the spot whose pads grow their lines' trees least; the rest by pin
    pcb tuck BOARD                         the circuit file's `tuck REF [MIL]` lines as the anchors, in order: the design's choice, kept with its block lines
    pcb where BOARD U6 [--near J8.3]       every clear spot U6 fits at 0/90/180/270, ranked by ratline to its nets' other pads; the best as a put line,
                                           a pour stitching via in the way with a drag each; a map tile of the top spots. Writes nothing
    pcb where BOARD via 185.1 -114.7       the nearest clear spots for that via, as drag lines; board frame, so KiCad's Y negated
    pcb bus BOARD +3V3 [--y Y]             a supply as one bottom-layer bus with a top-layer drop and a via per pin; power first.
                                           No --y: the row reaching most pads whose copper clears every other net; none clear, the nearest three named
    pcb bus BOARD +5V --pins C19,C20,C21 --y -100.85 --join 140.5,-103.3 192.3,-102.25
                                           on a routed board: drops to those pads only, the bus joined to the net where it runs.
                                           --y is one straight run, never laid around copper: crossing another net, it is refused naming the blocker at X,Y
    pcb bus BOARD +5V --layer F.Cu --pins J3.1,J4.1 --y -10.6 --amps 2
                                           the band on any copper layer (In1.Cu on 4 layers), sized to --amps by IPC-2221, else the net's class; KiCad
                                           fills the pours with and without it first: one it splits, or a pad it cuts off its pour, is refused, named
    pcb ground BOARD                       a via beside every surface-mount ground pad, one unfilled GND pour on both layers; after the buses
    pcb ground BOARD --stitch              after routing: a via beside every surface-mount ground pad where one fits, none in another net's pour, no pour, no track;
                                           on 4 layers each via reaches the In1.Cu plane, and an inner pour of another net fences only where ground pours that layer too
    pcb ground BOARD --drops               a block laid out alone: a drop via tied by a stub to every surface ground pad, off its open end,
                                           never under a body nor in a pad, no pour; pads within 3 mm of each other share one via, each by its own stub;
                                           the stub at the net's class track width (a track, not a blob), the via at pcb near PAD --via's first spot
                                           straight out along the pad's axis, a spot that walls another pin's lane out (pcb egress) passed for the next
    pcb via BOARD GND --at 9.2,-35.1 9.9,-35.1     a via exactly there, any net: more ways down for a heavy current, a walled-off patch of pour; refused with what is in the way and the nearest spot that fits
    pcb via BOARD GND --stitch 8            a lattice 8 mm apart, each where it fits; wanted rarely: astar has a via beside every plane pad already
    pcb via BOARD GND +3V3 [--via 24 --drill 12]   after pcb pour --add, before routing: a via to its pour beside every surface pad of each net, along the pad's axis, each by a straight stub to its pad.
                                           pcb astar --lay-first runs it itself after the near runs (pcb astar alone leaves these vias to astar); by hand it comes before them, and a bypass pin then gets a via of its own
                                           held off the edge by Board Setup's copper-to-edge and off a part by its .kicad_dru clearance rule; none in the mouth of
                                           another net's fine-pitch pin (0.85 mm straight out of its tip): the pad's via stands at its next spot, the net's line names pad and pin
    pcb widths BOARD [NET ...]            track length per net and per width, a net under its class width flagged thin; classed nets by default. Writes nothing
    pcb widths BOARD --set 7 --at X,Y [X,Y ...]   the track segment under each point (board frame, as strip --at) set to that width in mil; a point on no track is refused
    pcb heat BOARD loads.txt [--shade REF|X,Y,W,H] [--h 12]   the steady rise over ambient from a table of each part's watts: the copper as one
                                           spreading sheet, both faces to still air; mean and max, each part's board and junction rise, a map. Writes nothing
    pcb thermal BOARD U5 U6 [--grid 2]     open vias in each part's exposed pad, whatever its net, where they fit, and the pad's paste cut into windows clear of them. With no flag each pad takes what its paste has room for: four 0.6 mm vias; one at the centre where four leave the pad under 30 % paste; one of the Default class's smaller via where one of 0.6 mm still does; none, the pad named, where no via leaves it. --grid, --pitch, --via or --drill lays that in every pad named. A pad no via fits in is named and the verb exits 1; an exposed pad on no net is refused, it stays bare
    pcb strip BOARD [--net +5V]            every track, via and pour off the board, parts untouched: the copper verbs rerun from a hand-moved placement;
                                           the whole board stripped takes the routing's keepouts too (any that forbids no pads and no footprints)
    pcb strip BOARD --keep MCU             every track, via and pour off but the MCU block's own routing, inside its area
    pcb strip BOARD --at X,Y [--layer F.Cu] [--net N]   only the track or via under that point (board frame), each cut named with its net and
                                           layer: one bad run off a hand-laid net. Every layer unless --layer; with no --net it warns, naming each net cut;
                                           --end only what ends at the point: a stub laid over a bus, the bus kept. A point on no copper takes the
                                           nearest track within its width, named with how far off; a cut track leaves a fence where it ran
                                           (strip-fence, tracks only) so the re-route goes another way; --no-fence leaves none
    pcb strip BOARD --pours [--net GND]    the pours alone, tracks and vias kept: route before the pour, then pour again
    pcb cleanup BOARD [--batch] [--force]  hand-drawn or imported copper tidied, in rounds: collinear segments merged, staircases straightened, detours cut, ends put on their anchors, tracks squared to 0/45/90; KiCad's DRC judges each round. A board pcb astar routed is refused (its copper needs none; --force runs it anyway)
    pcb fanout BOARD U1 [--via 24 --drill 12] [--net A,B] [--reach 2.5]   a straight stub and a via off every live pin of U1, ground too, at the board's own clearances:
                                           out past the tip or in under the body (no exposed pad), neighbours staggered; one jog where straight will not fit
    pcb rules BOARD [--template jlc-2layer]   the house design rules into the project beside the board, then the DRC; seed does it on every new board
    pcb rules BOARD --part U1 0.127        a part that cannot escape at the class: its own clearance in BOARD.kicad_dru, U1's pads to anything
                                           (memberOfFootprint, never under 5 mil); again for U1 replaces it, the other rules kept
    pcb layers BOARD 4 [--stackup jlc-4layer]   a 2-layer board to 4 in place with KiCad's own model: In1.Cu and In2.Cu, JLC04161H-7628's stackup,
                                           every track, via, pad and pour where it was; then rules --template jlc-4layer and a GND plane on In1.Cu
    pcb nets BOARD [-o verdicts.json]       per net: complete, incomplete, shorted, dangling, unrouted (KiCad's DRC, zones refilled in memory)
    pcb nets AFTER --since BEFORE [--final] [--placement IN]   one route step judged: a short, or an open at the end, fails it (exit 1)
                                           with the placement finding, the parts in the way as pcb where lines; a detour the cleanup could not
                                           shorten is a `look:` line for the copper review, never a failure
    pcb drc BOARD --silk                   KiCad's silk checks on even where the project ignores them: counts, the reference labels' findings quoted
    pcb drc BOARD [--parity] [--no-refill] [-o report.json] [--project NAME.kicad_pro]   KiCad's DRC: errors by kind, clearance and short findings in full,
                                           unrouted as one count; exit 1 when one is quoted. Pours are refilled first
                                           (--refill is accepted, a no-op); --no-refill judges the fill as saved. Severities come from the .kicad_pro beside the board,
                                           or --project's for a copy saved elsewhere; it says when there is neither.
                                           Then `copper gaps`: every place copper stands under the board's minimum clearance
                                           (min_clearance in the .kicad_pro) from copper it does not touch, same net or not,
                                           on the refilled board: one line, the count, same net and different nets, by layer;
                                           reported, not among the errors, the exit unchanged
                                           (pcb gaps BOARD lists the places, exit 1 on any; its rule in pcb gaps --help).
                                           After KiCad's: ground traced, planes, hand solder (each through-hole pin joined to its
                                           pours by more copper than 10 mil spokes, with the total width into the pours), cleanup, taps
    pcb keep BOARD [NAME]                  save the board as build/pcb/BOARD.NAME.kicad_pcb; no NAME lists what is kept
    pcb blocks BOARD                       the block map, the board's KiCad groups read back into build/pcb/blocks.json; put and tuck do the same first.
                                           A part in no group keeps the block the map already gives it
    pcb blocks BOARD --group NAME REF ...  those parts as one KiCad group named NAME, taken out of any other: a section to lay out alone and move in whole
    pcb back BOARD NAME                    the board back to a kept state; what it replaces is kept as before-back
    pcb harvest DONOR.kicad_pcb BLOCK --block STEPPER   a routed copy of a library block, cut and renamed, as BLOCK's own board
    pcb stamp BOARD BLOCK --block STEPPER  BLOCK's board onto this board's pasted copy: the parts turned about its chip, the copper laid
    pcb stamp BOARD BLOCK --block LDO      a block whose circuit file has put lines: they replay about this board's copy of the root,
                                           refs mapped, pose words turned as the root is turned (`put U2 [DEG]`); its harvested copper after, if it has a board
    pcb stamp BOARD --from OUT1 --to OUT2 OUT3   OUT1's copper onto its siblings on this board, turned about each one's chip;
                                           a lead that ended on a pad ends on the sibling's matching pad, however that part sits

    pcb seed ... --islands                 the old seed: blocks as relaxed islands in a row
    pcb outline ASSY.step                  list the bodies in the STEP by assembly path and size; picks nothing
    pcb outline ASSY.step --body PCB       that body's outline read and printed: its size, edges, holes and cutouts, in the STEP's origin and axes;
                                           the board top is its largest flat face that faces up, and a tilted board is unrolled into its own plane.
                                           --body is a Fusion body name, occurrence name, or path. Every guess is printed. Writes nothing
    pcb wire BOARD "U1.39 U6.4; U1.38 U7.2"   a trace per pair, two pads of one net, straight, an L, one 45-degree bend, or A* at 0/45/90 on one layer; --layer F.Cu|B.Cu
    pcb wire BOARD "SW2.1 U1.27" --hv [top|bottom]   two layers: horizontal runs on the one named, vertical on the other, a via at each turn
    pcb wire BOARD "SW1.1 R3.2" --through 136.24,-106.3 131.9,-116.15   a via at each point, the legs alternating layers; pcb near finds the points
    pcb wire BOARD --path "U1.9 100,-52 via bottom 96,-20 60,-20 via top U3.11"   copper laid exactly as told: runs point to point, a via and a layer where named; a known pattern, not a search
    pcb wire BOARD --lock                  every track and via on the board locked, KiCad's lock, an explicit ask: pcb cleanup leaves them
    pcb wire BOARD --near [--easy] [--skip|--only REF|BLOCK,...]   every `near` line of the circuit file, in file order, before any via or pour: each line's pads
                                           joined nearest-first on the top, straight, an L or one 45 (never a search), no run past 1.5x the gap.
                                           Each net at its class width; never ground; a pad already reached by copper is not laid again.
                                           A net with a pour on the board is a rail, as ground is: its pads reach the pour by a via each (pcb via),
                                           and of a near line only its bypass pair, a cap's pad and the pin a `bypass` line gives it, is laid.
                                           A pair with a pad on each side is laid through the board: one via at the net's class size beside one
                                           of the two pads (on a line from its centre at 0, 45 or 90 degrees, its copper 0.15 to 1.15 mm off that
                                           pad, 0.15 mm or more off the other, never in a pad) and a run from each pad to it on that pad's side;
                                           the link of least copper that lays, no more than 1.5x its gap, the gap being the least copper that
                                           link could be were the two pads alone on the board (a pad over a pad: out to the via and back).
                                           The low-hanging fruit a hand router lays first (a client board's SW node went round a GND via);
                                           --easy then every other net's gaps the same way, shortest first: the router gets only the hard ones;
                                           run it after pcb via BOARD GND, so the ground vias are down first
                                           Each `tap PIN PAD` line first: PIN's one run from PAD, a search when no shape fits; nothing else lands on
                                           PIN or the run, and a fence round both keeps the router off until pcb keepout --strip
"""   # one entry per verb form; `pcb VERB --help` prints a verb's entries (_manual). The top-level help is the table above

import argparse
import os
import math
import re
import shlex
import shutil
import subprocess
import sys
import time

_T0 = time.monotonic()           # a look's lines say how long the look took, start to end
from pathlib import Path

ROUTING = "~/tools/pcb/docs/routing.md"      # the house routing procedure

from . import board as B
from . import units as U
from .render import to_svg, VIEW, DEFAULT as VIEW_DEFAULT

_ARGV: list = []


def _attr(mod: str, name: str):
    """A module's doc or help text for the parser; a module this env cannot import (lcsc2kicad is in
    ~/tools/.venv, not in pcb's own) gives a line saying so, so one verb's import does not stop the rest."""
    try:
        o = __import__(mod, fromlist=["x"])
        for k in name.split("."):
            o = getattr(o, k)
        return o
    except ImportError as e:
        return f"({mod} is not importable in this env: {e})"


def _live(name: str):
    """pcb.live's WINDOW, SOCKET_HELP or doc for the parser, without making every verb need lcsc2kicad:
    pcb.live imports it, and pcb's own venv (numpy, scipy: `pcb current`, `pcb heat`) does not have it."""
    try:
        return getattr(__import__("pcb.live", fromlist=["x"]), name)
    except ImportError as e:
        return {"WINDOW": "ipc:///tmp/kicad/api.sock",
                "SOCKET_HELP": f"the editor's API socket (pcb.live is not importable in this env: {e})"}.get(name, f"(pcb.live is not importable in this env: {e})")


def _numeric_venv(verb: str, argv: list) -> int | None:
    """A verb that solves with numpy and scipy, run from an env without them (the `pcb` command's
    ~/tools/.venv has lcsc2kicad and no scipy): the same arguments again under pcb's own venv, which
    has them. None when this env has them (go on here); else the verb's exit code."""
    import importlib.util
    if importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"):
        return None
    py = Path(__file__).resolve().parents[1] / ".venv" / "bin" / "python"
    if not py.exists():
        raise SystemExit(f"pcb {verb}: needs numpy and scipy, and neither this env ({sys.prefix}) nor {py.parent.parent} has them: "
                         f"cd {py.parents[2]} && uv sync --extra heat")
    k = argv.index(verb) if verb in argv else 0
    return subprocess.call([str(py), "-m", f"pcb.{verb}", *argv[k + 1:]])


def placement_findings(b) -> list[str]:
    """What a placed board must not have: a part past the outline (a
    connector may overhang its edge, so a J is named only when it is
    clear of the board), and two parts whose extents overlap. The lists
    the output-board session computed by hand after every move."""
    from .route import extent
    out = []
    if b.outline:
        xs = [p[0] for p in b.outline]; ys = [p[1] for p in b.outline]
        X0, X1, Y0, Y1 = min(xs), max(xs), min(ys), max(ys)
        for c in b.components:
            if c.mounting:                     # an ear's hole crosses the edge by design
                continue
            x0, y0, x1, y1 = extent(c)
            if x1 < X0 or x0 > X1 or y1 < Y0 or y0 > Y1:
                out.append(f"OFF BOARD: {c.ref} is clear of the outline")
            elif not c.ref.startswith("J") and (x0 < X0 - 0.01 or x1 > X1 + 0.01 or y0 < Y0 - 0.01 or y1 > Y1 + 0.01):
                out.append(f"OFF BOARD: {c.ref} crosses the outline")
    hits = [f"{a}/{c}" for a, c in sorted(_overlap_pairs(b))]
    if hits:
        out.append(f"OVERLAP: {len(hits)} pair(s) of parts share space: " + " ".join(hits[:12]) + (" ..." if len(hits) > 12 else ""))
    return out


def frame_hint(b, refs, findings: list[str]) -> list[str]:
    """The line after the OFF BOARD lines when every moved part sits at
    positive y and the outline is wholly at y <= 0: the board frame is Y up,
    so the interior is y 0 to -H, which is easy to get backwards."""
    if not b.outline or not refs:
        return []
    comps = [b.component(r) for r in refs]
    if any(c is None for c in comps):
        return []
    if not all(f"OFF BOARD: {c.ref} is clear of the outline" in findings for c in comps):
        return []
    ys = [p[1] for p in b.outline]
    if all(c.y > 0 for c in comps) and max(ys) <= 0:
        return [f"  the outline is at y 0 to {min(ys):g}; y is negative inside it"]
    return []


def board_clearance(path: Path) -> float:
    """The clearance put's pad test holds: KiCad's as its DRC reads it (kicad.rules)."""
    try:
        if path.suffix.lower() == ".kicad_pcb":
            from . import kicad
            return kicad.rules(path).clearance
    except Exception:
        pass
    return 0.2


def _overlap_pairs(b, clearance: float | None = None) -> set[tuple[str, str]]:
    """Every pair of parts that clash (against.clash): courtyard on courtyard on
    the same side, or a pad inside the clearance of another net's pad. Silk is
    not in it (put refused silk overlaps the project's DRC accepts)."""
    from .against import _pads_box, clash, court
    clr = board_clearance(b.path) if clearance is None else clearance
    comps = sorted(b.components, key=lambda c: c.ref)
    boxes = {}
    for c in comps:
        a, p = court(c), _pads_box(c)
        boxes[c.ref] = (min(a[0], p[0] - clr), min(a[1], p[1] - clr), max(a[2], p[2] + clr), max(a[3], p[3] + clr))
    out = set()
    for i, a in enumerate(comps):
        A = boxes[a.ref]
        for c in comps[i + 1:]:
            B_ = boxes[c.ref]
            if A[0] < B_[2] and B_[0] < A[2] and A[1] < B_[3] and B_[1] < A[3] and clash(a, c, clr):
                out.add((a.ref, c.ref))
    return out


def _same_pose(b0, b1, x: str, y: str) -> bool:
    """Whether two parts stand to each other as they did: neither moved, or both by one rigid move."""
    p0, q0, p1, q1 = b0.component(x), b0.component(y), b1.component(x), b1.component(y)
    if None in (p0, q0, p1, q1) or p0.side != p1.side or q0.side != q1.side:
        return False
    da = (p1.angle - p0.angle) % (2 * math.pi)
    if abs(((q1.angle - q0.angle) % (2 * math.pi)) - da) > 1e-6:
        return False
    rx, ry = q0.x - p0.x, q0.y - p0.y
    for t in (da, -da):                      # either sense of turn: the board's Y and the angle's sense differ by format
        c, s = math.cos(t), math.sin(t)
        if math.hypot(p1.x + rx * c - ry * s - q1.x, p1.y + rx * s + ry * c - q1.y) < 1e-3:
            return True
    return False


def _overlap_said(b, x: str, y: str, moved: set[str], clearance: float) -> str:
    """One refused pair, as put says it: what clashes and by how much, and whether the line moved both."""
    from .against import clash, clash_said
    what, d = clash(b.component(x), b.component(y), clearance) or ("courtyard", 0.0)
    if x in moved and y in moved:
        return f"{x} and {y} on each other where this line puts both ({clash_said(x, y, what, d, clearance)})"
    x, y = (x, y) if x in moved else (y, x)
    what, d = clash(b.component(x), b.component(y), clearance) or (what, d)
    return f"{x} on {y}, which this line does not move ({clash_said(x, y, what, d, clearance)})"


def _off_outline(b, refs: set[str]) -> list[str]:
    """The refs whose extent is wholly clear of the outline's box."""
    from .route import extent
    if not b.outline:
        return []
    xs = [p[0] for p in b.outline]; ys = [p[1] for p in b.outline]
    out = []
    for r in sorted(refs):
        e = extent(b.component(r))
        if e[2] < min(xs) or e[0] > max(xs) or e[3] < min(ys) or e[1] > max(ys):
            out.append(r)
    return out


def off_said(b, refs: list[str]) -> list[str]:
    if not refs:
        return []
    ys = [p[1] for p in b.outline]
    hint = f"; the outline is y {max(ys) + 0.0:g} to {min(ys) + 0.0:g}, Y negative inside" if max(ys) <= 0 else ""
    return [f"{r} off the board at ({b.component(r).x:g}, {b.component(r).y:g}){hint}; `move {r} DX DY` stages a part off it on purpose"
            for r in refs]


def _outside(b, c) -> bool:
    """Does the part's centre stand off the outline? (tuck.on_board's test, turned round)."""
    from .where import _inside
    poly = [(x, y) for x, y, *_ in (b.outline or [])]
    return len(poly) > 2 and not _inside(poly, c.x, c.y)


def _placeholder(file: Path, b) -> bool:
    """Is the outline still the one `pcb seed` drew (build/pcb/STEM.seeded copy)? Seed's
    rectangle round the parts is a placeholder: a block laid out alone has no outline yet."""
    if not b.outline:
        return False
    seeded = _work(file) / f"{file.stem}.seeded{file.suffix}"
    try:
        was = _load(seeded).outline if seeded.exists() else None
    except Exception:
        return False
    key = lambda o: sorted((round(p[0], 2) + 0.0, round(p[1], 2) + 0.0) for p in o)
    return bool(was) and key(was) == key(b.outline)


def staged(file: Path, b) -> str:
    """Why the board is a block staged alone, off any board, or "" (library
    blocks are laid out alone as repeatable sections, then composed; the outline is drawn
    round the island only when it is about to be routed): its outline is seed's placeholder,
    or every part stands off the outline."""
    if not b.outline:
        return ""
    if _placeholder(file, b):
        return "its outline is seed's placeholder"
    if b.components and all(_outside(b, c) for c in b.components if not c.mounting):
        return "every part stands off the outline"
    return ""


def staged_off(file: Path, before, after, off: list[str], putted: set[str], blocks: dict) -> list[str]:
    """Of the parts a put line leaves wholly off the outline, the ones on a staged block,
    which put lets go there: the outline is seed's placeholder, or the rest of the part's
    block (the parts this line does not put) stands off the outline, or, when the line puts
    the whole block, every part of it stood off before. A part of a block on a real board
    pushed off it is not one of them (the typo, `put J1 5 21`)."""
    if not off:
        return []
    if _placeholder(file, before):
        return list(off)
    # the line stages the whole board: every part off the outline where it leaves them (a library
    # block's board carries a real outline from its old placement; ch32x035g8u6-usb-3v3
    # evening: the stage line was refused part by part, "C1 off the board", and staged by `move`)
    parts = [c for c in after.components if not c.mounting]
    if parts and all(_outside(after, c) for c in parts):
        return list(off)
    home = {r: refs for refs in blocks.values() for r in refs}
    out = []
    for r in off:
        refs = [x for x in home.get(r, [r]) if after.component(x) is not None]
        rest = [x for x in refs if x not in putted]
        if rest:
            ok = all(_outside(after, after.component(x)) for x in rest)
        else:
            # the line puts the whole block: staged when it leaves every part of the block off the
            # outline, a block of two or more (one part put off alone is the typo), or when the block
            # stood off before
            ok = (all(before.component(x) is not None and _outside(before, before.component(x)) for x in refs)
                  or (len(refs) > 1 and all(_outside(after, after.component(x)) for x in refs)))
        if ok:
            out.append(r)
    return out


def put_lands_on(after, moved: set[str], before: set, fresh: set[str] = frozenset(), among: bool = False,
                 clearance: float | None = None) -> list[tuple[str, str]]:
    """put's refusal, on the board as a put line leaves it: each pair of a
    moved part and one that did not move whose extents now share space. A
    pair that overlapped before (`before`, _overlap_pairs of the board as
    it was) is not held against a move, nor a part still at the seed's
    spot (`fresh`): it is not placed. `pcb report` asks the same before it
    prints a put line (thermo run 2: two put lines it printed, put refused).
    `among`: two moved parts at their new spots count too; the line is
    checked as a whole, at its end state. The test is _overlap_pairs': courtyards and
    pads, not silk."""
    new = sorted(pr for pr in _overlap_pairs(after, clearance) - before if among or (pr[0] in moved) != (pr[1] in moved))
    new = [pr for pr in new if pr[0] in moved or pr[1] in moved]
    return [pr for pr in new if not ({pr[0], pr[1]} - moved) & fresh]


LAYER_ARGS = ("top", "bottom", "in1", "in2")


def _layer_arg(b: B.Board, name: str) -> int:
    """--layer's word as the Board's copper id: top 0, bottom 1, in1 2, in2 3; refused on a board without it."""
    lay = LAYER_ARGS.index(name)
    if lay not in b.through():
        raise SystemExit(f"--layer {name}: {b.path.name} has {len(b.through())} copper layers; pcb layers {b.path} 4 adds In1.Cu and In2.Cu")
    return lay


def _info(b: B.Board) -> None:
    xs = [x for x, _, _ in b.outline]; ys = [y for _, y, _ in b.outline]
    size = f"{max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f} mm" if xs else "no outline"
    top = sum(c.side == "Top" for c in b.components)
    bot = len(b.components) - top
    pads = [p for c in b.components for p in c.pads]
    unconnected = [f"{c.ref}.{p.number}" for c in b.components if not c.mounting for p in c.pads if p.net < 0]   # a hole has no net to miss
    print(f"{b.path.name}: KiCad board, {b.units}, board {size}, grid {b.grid:.3f} mm")
    print(f"layers: " + ", ".join(f"{i}={n}" for i, n in sorted(b.layers.items())))
    if b.version == "kicad":
        from .kicad import copper_name
        order = [0] + list(b.inner) + [1]
        per = {l: sorted({b.nets.get(q.net, "?") for q in b.pours if q.layer == l}) for l in order}
        print(f"copper: {len(order)} layers, " + ", ".join(copper_name(l) + (f" ({' '.join(per[l])} poured)" if per[l] else "") for l in order))
    print(f"parts: {len(b.components)} ({top} top, {bot} bottom), {len(b.patterns)} footprints, {len(pads)} pads")
    print(f"nets: {len(b.nets)}, ratlines {len(b.ratlines())} (derived), traces {len(b.traces)}, pours {len(b.pours)}")
    if unconnected:
        print(f"unconnected pads: {len(unconnected)}: " + " ".join(unconnected[:20]) + (" ..." if len(unconnected) > 20 else ""))
    for line in placement_findings(b):
        print(line)
    for c in b.components:
        print(f"  {c.ref:8} {c.side:6} ({c.x:8.2f}, {c.y:8.2f}) {c.pattern:10} {b.patterns[c.pattern].name if c.pattern in b.patterns else '?':20} {c.value}")
    for g in b.guesses:
        print(f"guess: {g}")


FINE_PITCH = 0.65          # mm, pad centre to pad centre: a TSSOP's or a QFN's row, not a SOIC's 1.27


def fine_pitch(c: B.Component) -> float | None:
    """The part's closest surface pad pitch in mm when it is 0.65 or under
    on eight pads or more (the parts pcb fanout claims escape room for);
    else None."""
    smd = [p for p in c.pads if p.side != "Both" and p.net is not None and p.number]
    if len(smd) < 8:
        return None
    best = min(math.hypot(p.x - q.x, p.y - q.y) for i, p in enumerate(smd) for q in smd[i + 1:])
    return round(best, 3) if 0.05 < best <= FINE_PITCH + 1e-6 else None


def _circuit_power(file: Path) -> list[str]:
    """The circuit file's `power` line's nets as written; [] when there is no circuit file."""
    try:
        from sch.circuit import parse
        circ = circuit_file(file)
        return list(parse(circ).power_order) if circ else []
    except (Exception, SystemExit):
        return []


def _circuit_connectors(file: Path) -> set[str]:
    """The circuit file's parts said kind=connector; empty when there is no circuit file."""
    try:
        from sch.circuit import parse
        circ = circuit_file(file)
        return {pt[0] for pt in parse(circ).parts if len(pt) > 3 and pt[3] == "connector"} if circ else set()
    except (Exception, SystemExit):
        return set()


def _window(b: B.Board, what: str | None, margin: float | None = None) -> tuple[tuple[float, float, float, float], str]:
    if what is None:
        # the outline and every placed part, parked off-board or not
        xs = [x for x, _, _ in b.outline]; ys = [y for _, y, _ in b.outline]
        for c in b.components:
            x0, y0, x1, y1 = c.bbox()
            xs += [x0, x1]; ys += [y0, y1]
        m = 2.0
        return (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m), "board"
    if "," in what:
        what = what.strip()  # propose's window comes with a leading space so a negative x is no option
        x, y, w, h = (float(v) for v in what.split(","))
        return (x, y, x + w, y + h), what.replace(",", "_")
    c = b.component(what)
    if c is None:
        raise SystemExit(f"no component {what!r}; refs: " + " ".join(sorted(k.ref for k in b.components)))
    x0, y0, x1, y1 = c.bbox()
    # a part's own size, at least 3 mm: an 0603 came out as an 80 px sliver
    # with no copper around it, so a look after a move asks for more
    m = margin if margin is not None else max(3.0, (x1 - x0) * 0.6, (y1 - y0) * 0.6)
    return (x0 - m, y0 - m, x1 + m, y1 + m), what


def _outline(a) -> int:
    from . import step
    if a.grow:
        side, mm = a.grow[0], a.grow[1]
        try:
            mm = float(mm)
        except ValueError:
            raise SystemExit(f"--grow SIDE MM: {mm!r} is not a number")
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--grow wants --into FILE.kicad_pcb, the board whose edge moves")
        from . import kicad
        out = a.o or a.into
        if out == a.into:
            _keep(a.into, "outline")
        b0 = kicad.load(Path(a.into))
        rep = kicad.grow(Path(a.into), Path(out), side, mm)
        print(f"{out}: {side} edge {rep['from']:g} -> {rep['to']:g} mm ({mm:+g}); {rep['edge_points']} outline point(s) moved; pours untouched, pcb pour --fit NAME refits one")
        b = kicad.load(Path(out))
        if Path(out) == Path(a.into):
            from . import review as RV
            said = RV.carry_outline(Path(out), b0, b, f"grown {side} {mm:+g} mm")
            if said:
                print(f"  {said}")
        _redraw(Path(out), b, f"grow {side} {mm:+g}")
        for line in drc_report(Path(out))[0]:
            print(line)
        return 0
    if a.holes:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--holes wants --into FILE.kicad_pcb, the board that takes the holes")
        from . import kicad
        out = a.o or a.into
        if [c.lower() for c in a.holes] == ["none"]:
            tmp = Path(out).with_name(Path(out).stem + ".holes-trial" + Path(out).suffix)
            gone = kicad.remove_corner_holes(Path(a.into), tmp)       # refused before the before-copy
            if out == a.into:
                _keep(a.into, "outline")
            tmp.replace(out)
            print(f"{out}: {len(gone)} corner hole(s) off ({', '.join(gone)}); the outline is as it was")
            print("next: pcb outline --ears SIDES --into BOARD --screw M3   mounting, a choice per board; then the layout review, since the outline hash changes")
            b = kicad.load(Path(out))
            _redraw(Path(out), b, "holes none")
            return 0
        tmp = Path(out).with_name(Path(out).stem + ".holes-trial" + Path(out).suffix)
        rep = kicad.corner_holes(Path(a.into), tmp, a.holes, a.screw, a.inset)   # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        for hh in rep["holes"]:
            print(f"  {hh['ref']:4} {hh['name']:3} hole {rep['drill']:g} mm at ({hh['at'][0]:.3f}, {-hh['at'][1]:.3f}); "
                  f"head {hh['head_gap']:.2f} mm from {hh['head_pad'] or 'no pad'}")
        print(f"{out}: {len(rep['holes'])} {rep['screw']} hole(s) {rep['inset']:g} mm in from the corners; the outline is as it was")
        for line in drc_report(Path(out))[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, f"holes {' '.join(a.holes)}")
        return 0
    if a.hole_at:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--hole-at wants --into FILE.kicad_pcb, the board that takes the holes")
        if len(a.hole_at) % 2:
            raise SystemExit("--hole-at X Y [X Y ...]: an odd count of numbers, so one hole has no Y")
        from . import kicad
        out = a.o or a.into
        pts = list(zip(a.hole_at[0::2], a.hole_at[1::2]))
        tmp = Path(out).with_name(Path(out).stem + ".holes-trial" + Path(out).suffix)
        rep = kicad.holes_at(Path(a.into), tmp, pts, a.screw)            # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        for hh in rep["holes"]:
            print(f"  {hh['ref']:4} hole {rep['drill']:g} mm at ({hh['at'][0]:.3f}, {-hh['at'][1]:.3f}); "
                  f"head {hh['head_gap']:.2f} mm from {hh['head_pad'] or 'no pad'}")
        print(f"{out}: {len(rep['holes'])} {rep['screw']} hole(s) at the points given (board frame, Y up); the outline is as it was")
        for line in drc_report(Path(out))[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, f"hole-at {len(pts)}")
        return 0
    if a.ears:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--ears wants --into FILE.kicad_pcb, the board that takes the tabs")
        from . import kicad
        out = a.o or a.into
        tmp = Path(out).with_name(Path(out).stem + ".ears-trial" + Path(out).suffix)
        if [c.lower() for c in a.ears] == ["none"]:
            rep = kicad.ears_off(Path(a.into), tmp)                   # refused before the before-copy
            if out == a.into:
                _keep(a.into, "outline")
            tmp.replace(out)
            x0, y0, x1, y1 = rep["body"]
            print(f"{out}: ears off, {len(rep['holes'])} hole(s) gone ({', '.join(rep['holes']) or 'none'}); "
                  f"outline the plain {x1 - x0:g} x {y1 - y0:g} mm rectangle, x {x0:g} to {x1:g}, y {-y0:g} to {-y1:g} (board frame)"
                  + (f"; pour {', '.join(rep['shrunk'])} back on it, fill dropped" if rep["shrunk"] else "")
                  + (f"; pour {', '.join(rep['past'])} reaches past it: pcb pour --fit" if rep["past"] else ""))
            print("next: pcb outline --ears left right --into BOARD --screw M3   every ear in one call; then the layout review, since the outline hash changes")
            b = kicad.load(Path(out))
            _redraw(Path(out), b, "ears none")
            return 0
        rep = kicad.ears(Path(a.into), tmp, a.ears, a.screw)          # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        for hh in rep["holes"]:
            print(f"  {hh['ref']:4} {hh['name']:18} hole {rep['drill']:g} mm at ({hh['at'][0]:.3f}, {hh['at'][1]:.3f}); "
                  f"head {hh['head_gap']:.2f} mm from {hh['head_pad'] or 'no pad'}")
        x0, y0, x1, y1 = rep["extent"]
        print(f"{out}: {len(rep['holes'])} {rep['screw']} ear(s), {2 * rep['half']:g} mm tabs; outline one loop of {rep['edges']} items "
              f"({rep['arcs']} arcs), {x1 - x0:.2f} x {y1 - y0:.2f} mm over the tabs; "
              + (f"pour {', '.join(rep['grown'])} grown over the tabs" if rep["grown"] else "no pour filled the old rectangle")
              + (f"; left as drawn: {', '.join(rep['left'])}" if rep["left"] else ""))
        print("  filling the pours (KiCad's DRC, --refill):")
        for line in drc_report(Path(out), refill=True)[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, f"ears {' '.join(a.ears)}")
        return 0
    if a.slot:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--slot wants --into FILE.kicad_pcb, the board the slot is cut through")
        x1, y1, x2, y2 = a.slot
        from . import kicad
        out = a.o or a.into
        tmp = Path(out).with_name(Path(out).stem + ".slot-trial" + Path(out).suffix)
        rep = kicad.slot(Path(a.into), tmp, (x1, y1), (x2, y2), a.width)
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        print(f"{out}: slot ({x1:g}, {y1:g}) to ({x2:g}, {y2:g}), {rep['width']:g} mm wide, {rep['length']:g} mm end to end (board frame, Y up)")
        for line in drc_report(Path(out), refill=True)[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, "slot")
        return 0
    if a.notch:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--notch wants --into FILE.kicad_pcb, the board whose edge takes the notch")
        ref, w, dp = a.notch
        try:
            w, dp = float(w), float(dp)
        except ValueError:
            raise SystemExit(f"--notch REF W D: {w!r} and {dp!r} are mm")
        from . import kicad
        out = a.o or a.into
        tmp = Path(out).with_name(Path(out).stem + ".notch-trial" + Path(out).suffix)
        ch = float(a.chamfer) if a.chamfer is not None else 0.0
        rep = kicad.notch(Path(a.into), tmp, ref, w, dp, a.radius, ch, a.side, mouth=a.mouth or 0.0)  # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        (fx, fy), (tx, ty) = rep["from"], rep["to"]
        (bx, by), (cx, cy) = rep["back"]
        corners = f"corners chamfered {ch:g}" if ch else f"inner corners R{a.radius:g}" + (f", outside corners R{a.mouth:g}" if a.mouth else "")
        print(f"{out}: {w:g} x {dp:g} mm notch for {ref}, {corners}: edge open from ({fx:.3f}, {fy:.3f}) to ({tx:.3f}, {ty:.3f}), "
              f"back wall ({bx:.3f}, {by:.3f}) to ({cx:.3f}, {cy:.3f}), KiCad's frame; {ref}'s origin {rep['offset']:.3f} mm in from the edge")
        for line in drc_report(Path(out), refill=True)[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, f"notch {ref}")
        return 0
    if a.snap is not None:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--snap wants --into FILE.kicad_pcb, the board whose outline closes")
        from . import kicad
        out = a.o or a.into
        if out == a.into:
            _keep(a.into, "outline")
        moves, still = kicad.snap_outline(Path(a.into), Path(out), a.snap)
        for m in moves:
            print(f"  ({m['from'][0]:g}, {m['from'][1]:g}) -> ({m['to'][0]:g}, {m['to'][1]:g}), gap {m['gap'] * 1000:.0f} um")
        print(f"{out}: {len(moves)} edge end(s) moved within {a.snap:g} mm, KiCad's frame; "
              + ("outline closed" if not still else f"{len(still)} gap(s) still open: "
                 + ", ".join(f"({p[0]:g}, {p[1]:g}) to ({q[0]:g}, {q[1]:g}) {d * 1000:.0f} um" for p, q, d in still) + "; a wider --snap TOL takes a wider gap"))
        for line in drc_report(Path(out))[0]:
            print(line)
        return 0
    if a.round is not None:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--round wants --into FILE.kicad_pcb, the board whose corners are rounded")
        from . import kicad
        out = a.o or a.into
        tmp = Path(out).with_name(Path(out).stem + ".round-trial" + Path(out).suffix)
        rep = kicad.round_corners(Path(a.into), tmp, float(a.round))         # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        print(f"{out}: outer corners rounded R{rep['radius']:g}: {' '.join(rep['corners'])}")
        print("next: pcb drc BOARD (it refills the pours): copper a rounded corner reaches is named there; the outline hash changed, so the layout review again")
        print(f"undo: pcb back {out} before-outline")
        return 0
    if a.chamfer is not None:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--chamfer wants --into FILE.kicad_pcb, the board whose corners are cut")
        from . import kicad
        legs = None if str(a.chamfer).lower() == "concentric" else float(a.chamfer)
        out = a.o or a.into
        tmp = Path(out).with_name(Path(out).stem + ".chamfer-trial" + Path(out).suffix)
        rep = kicad.chamfer(Path(a.into), tmp, legs)                 # refused before the before-copy
        if out == a.into:
            _keep(a.into, "outline")
        tmp.replace(out)
        x0, y0, x1, y1 = rep["rect"]
        print(f"{out}: four 45-degree chamfers, {rep['legs']:g} mm legs, on the {x1 - x0:g} x {y1 - y0:g} rectangle"
              + (f" (concentric with the {rep['holes']} mounting holes: leg = inset x (2 - sqrt 2))" if legs is None else ""))
        print("next: pcb drc BOARD (it refills the pours): copper inside a cut corner is named there; the outline hash changed, so the layout review again")
        for line in drc_report(Path(out))[0]:
            print(line)
        b = kicad.load(Path(out))
        _redraw(Path(out), b, f"chamfer {rep['legs']:g}")
        return 0
    if a.fit is not None:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--fit wants --into FILE.kicad_pcb, the board whose parts the rectangle goes round")
        from . import kicad
        out = a.o or a.into
        if out == a.into:
            _keep(a.into, "outline")
        b0 = kicad.load(Path(a.into))
        x0, y0, x1, y1 = kicad.fit_rect(Path(a.into), a.fit)
        kicad.rect(Path(a.into), Path(out), x1 - x0, y1 - y0, x0, y0)
        print(f"{out}: outline {x1 - x0:.2f} x {y1 - y0:.2f} mm round every courtyard (+{a.fit:g} mm): x {x0:g} to {x1:g}, y {-y0:g} to {-y1:g} (board frame); "
              "every other Edge.Cuts item gone; parts, tracks and pours untouched")
        b = kicad.load(Path(out))
        from . import review as RV
        said = RV.carry_outline(Path(out), b0, b, f"fitted +{a.fit:g} mm") if Path(out) == Path(a.into) else ""
        if said:
            # the outline round a block laid out alone is drawn just before its route
            print(f"  {said}")
            print("next: pcb pour BOARD --fit NAME (or NET:LAYER) for a pour that filled the old outline; then the route")
        else:
            print("next: pcb pour BOARD --fit NAME (or NET:LAYER) for a pour that filled the old outline; the outline hash changed, so the layout review again")
        _redraw(Path(out), b, "fit")
        return 0
    if a.rect:
        if not a.into or Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--rect wants --into FILE.kicad_pcb (the board to give the rectangle to)")
        w, h = a.rect
        out = a.o or a.into
        if out == a.into:
            _keep(a.into, "outline")
        from . import kicad
        kicad.rect(Path(a.into), Path(out), w, h)
        print(f"{out}: outline {w:g} x {h:g} mm: x 0 to {w:g}, y 0 to {-h:g} (board frame, Y up); put parts inside that")
        return 0
    if a.step is None:
        raise SystemExit("outline wants a STEP file, or --rect W H --into FILE.kicad_pcb")
    if a.body is None:
        bs, notes = step.bodies(a.step)
        for b in bs:
            x0, y0, z0, x1, y1, z1 = b.bbox
            print(f"#{b.tag:<3} {b.path or b.name or '(unnamed)':44} {x1 - x0:7.1f} x {y1 - y0:7.1f} x {z1 - z0:5.2f} mm  at z {z0:.2f}..{z1:.2f}")
        for n in notes:
            print(f"  {n}")
        return 0
    o = step.outline(a.step, a.body, a.tol)
    x0, y0, x1, y1 = o.outer.bbox()
    kinds = {}
    for e in o.outer.edges:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
    print(f"{o.body.name or '#' + str(o.body.tag)}: top at z={o.frame.origin[2]:.2f}, tilt {o.frame.tilt_deg:.2f} deg, outline {x1 - x0:.2f} x {y1 - y0:.2f} mm "
          f"from ({x0:.2f}, {y0:.2f}), " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) + f", {len(o.holes)} holes, {len(o.cutouts)} cutouts")
    for (cx, cy), d in o.holes:
        print(f"  hole {d:.2f} mm at ({cx:.2f}, {cy:.2f})")
    for n in o.notes:
        print(f"  {n}")
    if a.into:
        if Path(a.into).suffix != ".kicad_pcb":
            raise SystemExit("--into wants FILE.kicad_pcb, the board that takes the STEP body's outline")
        from . import kicad
        out = a.o or a.into
        if out == a.into:
            _keep(a.into, "outline")
        b0 = kicad.load(Path(a.into))
        rep = kicad.outline_loops(Path(a.into), Path(out), o.outer, o.cutouts, o.holes)
        print(f"{out}: outline {x1 - x0:.2f} x {y1 - y0:.2f} mm from the STEP: x {x0:g} to {x1:g}, y {y0:g} to {y1:g} (board frame, Y up, the STEP's own X and Y); "
              f"{rep['line']} lines, {rep['arc']} arcs" + (f", {rep['chord']} chords" if rep["chord"] else "")
              + (f", {rep['cutouts']} cutouts" if rep["cutouts"] else "") + (f", {rep['holes']} holes as Edge.Cuts circles" if rep["holes"] else "")
              + "; every other Edge.Cuts item gone; parts, tracks and pours untouched")
        b = kicad.load(Path(out))
        if Path(out) == Path(a.into):
            from . import review as RV
            said = RV.carry_outline(Path(out), b0, b, "from the STEP")
            if said:
                print(f"  {said}")
        print("next: pcb outline --hole-at X Y [X Y ...] --screw M2.5 --into BOARD   a MountingHole at each post, in the same frame; pcb put for the parts the enclosure fixes")
        _redraw(Path(out), b, "outline from STEP")
    return 0


def _seed(a) -> int:
    if a.sheet.suffix.lower() == ".kicad_sch":
        return _seed_kicad(a)
    raise SystemExit(f"{a.sheet.name}: seed takes NAME.kicad_sch")


def _replayed(layout) -> bool:
    """A design of pages pulled from the person's own sheets: no tiles, and
    sch's gate is the windows an agent drew on (sch/status.py). A pulled
    one-sheet drawing is gated like any other -- the replay
    after the pull records its tiles as the person's look -- so only pages
    skip the tile gate here (the legacy sheet's board, was one sheet that sch
    had promoted; its replay now signs it)."""
    import json
    try:
        d = json.loads(layout.read_text())
        return bool(d.get("pulled") and d.get("pulled_pages"))
    except Exception:
        return False


def _net_classes(sheet: Path, board: Path, pj, seeding: bool = False) -> None:
    """The circuit file's `class` lines into the project beside the board,
    printed, after the Default class is held against the board's finest
    pitch (minimums.py): a seed whose circuit file names no
    Default takes the widest one that leaves those pins and turns their row
    whole; a Default the circuit file names, or an update's, that the part's
    own pads and pitch cannot take is refused, the classes left unwritten.
    How a row fans out past its pads is the router's."""
    from . import kicad
    circuit = pj.circuit if pj else None
    if pj and (not circuit or not circuit.exists()):
        # an import keeps its own sheet name (a client board
        # Adapter) beside a circuit file named for the design: the design's
        # one circuit file is the one
        from sch.project import circuit_of
        circuit = circuit_of(Path(pj.root))
    classes, nets = [], []
    if circuit and circuit.exists():
        try:
            import importlib
            said = importlib.import_module("sch.circuit").parse(circuit)
            classes, nets = said.classes, said.nets
        except (ImportError, ValueError) as e:
            print(f"  classes: {circuit.name} not read: {e}")
            circuit = None
    fit = _hold_default(sheet, board, circuit, classes, seeding)
    if classes:
        for n in kicad.apply_classes(board.with_suffix(".kicad_pro"), classes, kicad.netlist(sheet), nets):
            print(f"  {n}")
    if fit:
        _fit_default(board, *fit)


def _hold_default(sheet: Path, board: Path, circuit, classes: list, seeding: bool):
    """The Default class this board will carry (the project's, the circuit
    file's `class Default` line over it) against the narrowest pitch on the
    board. Prints the check; refuses (SystemExit) a class too wide unless a
    seed sets it, the circuit file being silent: then ((track, clearance),
    the row that decides) for _fit_default, after apply_classes. An update
    of a board that already carries routed copper is warned, loud, and goes
    through (on the boards the check found: a routed
    board is past the class line; a seed and a board with no copper yet refuse)."""
    from . import kicad, minimums as M
    have = _default_class(board.with_suffix(".kicad_pro"))
    said = next((nums for name, nums, _ in classes if name == "Default"), {})
    t = said.get("track_width", have.get("track_width", 0.2))
    c = said.get("clearance", have.get("clearance", 0.2))
    loaded = kicad.load(board)
    row, miss, good = M.check(loaded, t, c)
    if row is None:
        return None
    rows = M.pin_rows(loaded)
    cls = f"{U.num(t)} / {U.num(c)} mil"
    if not miss:
        # the class leaves every pin; how a fine row turns past the pads is the router's work
        turned = next((r for r in rows if M.turn(t, c, r)), None)
        print(f"  class Default {cls} leaves the finest pins on the board: {M.part(row)}")
        if turned:
            print(f"    past {turned['ref']}'s pads: {M.turn(t, c, turned)}")
        return None
    why = "; ".join(miss)
    where = f"{circuit.parent.name}/{circuit.name}" if circuit else "the circuit file"
    if good is None:
        row = next(r for r in rows if M.fit(r) is None)
        why = "; ".join(M.misses(*M.LADDER[-1], row))
        _refuse_or_warn(board, seeding, f"{board.name}: no class down to the 5 / 5 mil floor leaves {M.part(row)}: {why}.\n"
                        f"  next: a part of wider pitch (parts find), or a finer fab tier and its template (pcb rules --help)")
        return None
    fix = M.line(*(M.nearest(t, rows) or good))
    if seeding and not said:
        return good, row
    whose = (f"the circuit file's `class Default` line ({where})" if said
             else "the board's Default class, which the circuit file does not name")
    _refuse_or_warn(board, seeding, f"{board.name}: {whose}, {cls}, cannot leave {M.part(row)}: {why}.\n"
                    f"  the class that fits: `{fix}` (what the part's own pads and pitch take; how the row fans out is the router's)\n"
                    f"  next: {'change that line to' if said else 'add to ' + where + ':'} `{fix}`, then pcb update {sheet}")
    return None


def _routed(board: Path) -> int:
    """The tracks, arcs and vias on the board, by the file's own lines (seed's count)."""
    text = board.read_text(encoding="utf-8", errors="replace")
    return sum(text.count(f"\n\t({k}") for k in ("segment", "arc", "via"))


def _refuse_or_warn(board: Path, seeding: bool, msg: str) -> None:
    """A Default class too wide for the board's pins: refused on a seed and on a board with
    no copper yet; a routed board's update is warned, loud, and goes on."""
    n = 0 if seeding else _routed(board)
    if not n:
        raise SystemExit(msg)
    print(f"  WARNING, not refused: the board carries {n} routed track(s) and via(s), so the update goes on.\n"
          + "\n".join("  WARNING " + l.strip() for l in msg.splitlines()))


def _fit_default(board: Path, good: tuple[float, float], row: dict) -> None:
    """A seed's Default set to the class _hold_default found, the circuit file naming none."""
    import json
    from . import minimums as M
    pro = board.with_suffix(".kicad_pro")
    d = json.loads(pro.read_text())
    dflt = next(c for c in d["net_settings"]["classes"] if c.get("name") == "Default")
    old = f"{U.num(dflt.get('track_width', 0.2))} / {U.num(dflt.get('clearance', 0.2))} mil"
    dflt["track_width"], dflt["clearance"] = good
    pro.write_text(json.dumps(d, indent=2) + "\n")
    print(f"  class Default {U.num(good[0])} / {U.num(good[1])} mil, not the template's {old}: the widest that leaves {M.part(row)} and turns its row whole"
          f"; the circuit file can say it, or a wider one the part's pads take: `{M.line(*good)}`")


def _drc_lines(viol) -> list[str]:
    """A seed's or update's DRC said short: each error and parity finding on its line, but the
    unconnected items, which an unrouted board has on every net, one line counted by net (svf
    run 4, row 15: 130 lines of them before the summary)."""
    import re
    from collections import Counter
    out, open_ = [], Counter()
    for sev, typ, txt in viol:
        if typ == "unconnected_items":
            m = re.search(r"\[[^\[\]]*?\[([^\]]+)\]", txt)
            open_[m.group(1) if m else "?"] += 1
        elif sev == "error" or "parity" in typ:
            out.append(f"  {'FAIL drc:' if sev == 'error' else 'drc:'} {typ}: {U.kicad_text(txt)[:200]}")
    if open_:
        out.append(f"  unconnected (the route joins them): {sum(open_.values())} on {len(open_)} nets: "
                   + ", ".join(f"{n} {c}" for n, c in sorted(open_.items(), key=lambda kv: (-kv[1], kv[0]))))
    errs = sum(1 for v in viol if v[0] == "error")
    out.append(f"  kicad: DRC with schematic parity: {errs} errors, {len(viol) - errs} warnings")
    return out


def _staged_newer(sheet: Path, pj) -> Path | None:
    """The staged build/sch sheet when it is newer than this one (a review filed but not rebuilt,
    or a rebuild the gate did not promote): the board would take the old pin map."""
    try:
        import importlib
        staged = importlib.import_module("sch.status")._staged(pj, "kicad") if pj else None
    except (ImportError, AttributeError):
        staged = None
    if staged is not None and Path(staged).exists() and Path(staged).stat().st_mtime > Path(sheet).stat().st_mtime + 60:
        return Path(staged)
    return None


def _seed_kicad(a) -> int:
    """A KiCad board beside the sheet, from KiCad's netlist of it and the
    footprints sch wrote; KiCad's DRC with schematic parity as the check,
    KiCad's render as the look. The review gate is the one sch keeps."""
    from . import kicad
    try:
        import importlib
        sch_project = importlib.import_module("sch.project").project
        review = importlib.import_module("sch.review")
    except ImportError:
        sch_project = review = None
    pj = sch_project(a.sheet.resolve()) if sch_project else None   # against the design, not the working folder (midi dry run)
    layout = a.layout or (pj.layout if pj else a.sheet.with_suffix(".layout.json"))
    # the staged build in build/sch, with the promoted sheet standing in kicad/: a board seeded beside the
    # staged sheet is apart from the project KiCad opens (pos-charging, 12/11: four boards seeded so, and the
    # project opened with the schematic alone). -o is the caller's own place for it
    live = pj.sheet("kicad") if pj is not None and hasattr(pj, "sheet") else None
    in_work = pj is not None and hasattr(pj, "work") and a.sheet.resolve().is_relative_to(Path(pj.work).resolve())
    if in_work and live is not None and Path(live).exists() and not a.o:
        raise SystemExit(f"{a.sheet}: refused, that is the staged build in build/sch: a board seeded beside it stands apart "
                         f"from the project KiCad opens ({Path(live).with_suffix('.kicad_pro')} finds the sheet and no board). "
                         f"pcb seed {live}{' --open' if getattr(a, 'open', False) else ''} seeds it beside the project")
    if not layout.exists():
        raise SystemExit(f"no layout {layout}; sch build writes it into build/sch/")
    if pj and review is not None and pj.tiles.exists() and not _replayed(layout):
        bad = review.gate(pj)
        if bad and not getattr(a, "open", False):
            raise SystemExit(f"{a.sheet.name}: NOT DONE — the drafter looks first: {review.call(pj.root)}, then rebuild:\n  " + "\n  ".join(bad)
                             + "\n  (pcb seed --open seeds it anyway and records what was open)")
        if bad:
            note = a.sheet.parent / "seeded-open.txt"
            note.write_text(f"seeded with pcb seed --open, {time.strftime('%Y-%m-%d %H:%M')}; open at the sheet gate:\n  " + "\n  ".join(bad) + "\n")
            print(f"seed --open: the sheet is not signed; {len(bad)} open, listed in {note}")
    # the board from an older sheet than the one staged: pcb update refuses it the same way (SHT40 breakout:
    # seeded with the EP still on GND, the fix staged in build/sch, found only by pcb report)
    staged = _staged_newer(a.sheet, pj)
    if staged is not None:
        why = (f"{a.sheet.name} is older than the staged build {staged}: the board would take the old sheet; "
               f"sch build docs/{pj.name}.txt --for kicad promotes it, then seed")
        if not getattr(a, "open", False):
            raise SystemExit(why + " (pcb seed --open seeds the older sheet anyway)")
        print(f"seed --open: {why}")
    out = a.o or a.sheet.with_suffix(".kicad_pcb")
    if out.exists():
        # a seed is a new board: over a placed and routed one it throws the
        # work away (the client test board and the SVF block were guarded
        # only by hand before this
        text = out.read_text(encoding="utf-8", errors="replace")
        copper = text.count("\n\t(segment") + text.count("\n\t(via")
        if copper and not getattr(a, "over", False):
            raise SystemExit(f"{out.name} already has {copper} track(s) and via(s); a seed would replace it.\n"
                             f"  the sheet's changes onto it, placement and copper kept: pcb update {a.sheet}\n"
                             f"  a new board anyway: pcb seed {a.sheet} --over (the old one kept as before-seed)")
        # a second --over never overwrites the first's before-seed: that one is the routed original
        # (buttons r1: the second run left only the first seed's output in build/)
        prev = _states(out) / f"{out.stem}.before-seed{out.suffix}"
        if prev.exists() and prev.read_bytes() != out.read_bytes():
            dated = prev.with_name(f"{out.stem}.before-seed-{time.strftime('%Y%m%d-%H%M%S', time.localtime(prev.stat().st_mtime))}{out.suffix}")
            prev.rename(dated)
            print(f"  the earlier before-seed kept as {dated.name}")
        kept = _keep(out, "seed")
        # the copy that has the outline: on a second --over the board replaced is the first run's bare seed,
        # and its outline is in the dated copy (buttons r2: the line named the bare seed). The layer
        # table names Edge.Cuts on every board, so an outline is a drawing on that layer
        drawn = lambda t: '(layer "Edge.Cuts")' in t
        has = kept if drawn(text) else next(
            (p for p in sorted(_states(out).glob(f"{out.stem}.before-seed-*{out.suffix}"), reverse=True)
             if drawn(p.read_text(encoding="utf-8", errors="replace"))), None)
        if has is not None:
            print(f"  the old outline and mounting holes are not carried onto the new board: they are in {has}; "
                  f"pcb outline --rect/--holes/--chamfer rebuilds them (the old Edge.Cuts read from that copy)")
    placed, blocks, notes = kicad.seed(a.sheet, layout, out, islands=a.islands)
    shutil.copyfile(out, _work(out) / f"{out.stem}.seeded.kicad_pcb")
    print(f"{out}: {len(placed)} parts, {len(blocks)} blocks: " + ", ".join(f"{n}({len(r)})" for n, r in blocks))
    for n in notes:
        print(f"  {n}")
    t_ = kicad.rules_template("jlc-2layer")
    for n in kicad.apply_rules(out.with_suffix(".kicad_pro"), t_):      # the house rules on every new board
        print(f"  {n}")
    _net_classes(a.sheet, out, pj, seeding=True)
    viol, why = kicad.drc(out)
    if why:
        print(f"  kicad: {why}")
    else:
        for line in _drc_lines(viol):
            print(line)
        for line in _parity_names(out):
            print(line)
    png = _work(out) / "tiles" / "look-board.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    if kicad.render(out, png):
        print(png)
    if in_work and not a.o:
        print(f"  {out.name} stands beside the staged sheet in {out.parent}; {pj.name} has no promoted sheet yet, and its "
              f"project folder {Path(live).parent} has no board")
    return 0


def _work(path: Path) -> Path:
    """Where pcb's by-products go: build/pcb/ under the design folder,
    which is the board's folder or, when the board sits in kicad/,
    the folder above. The path is resolved first: a
    bare NAME.kicad_pcb run from inside kicad/ has the parent '.', whose
    name is no target's, and its by-products landed in kicad/build."""
    root = path.resolve().parent
    up = next((q for q in path.resolve().parents if q.name == "pcb" and q.parent.name == "build"), None)
    if up is not None:
        # a board anywhere under build/pcb (a try's build/pcb/tries/wk/s1)
        # keeps its by-products in that build/pcb, not in a new build/ of its own
        root = up.parent.parent
    elif root.name == "kicad":
        root = root.parent                      # the board sits in its target's folder (sch tidy)
    w = root / "build" / "pcb"
    w.mkdir(parents=True, exist_ok=True)
    from sch.project import keep_scratch_out          # build/ is scratch, out of git but its state
    keep_scratch_out(w.parent)
    return w


def _states(path: Path) -> Path:
    """Where a board's before-copies and kept states go: _work(path), except
    for a board in a run folder under build/pcb (build/pcb/route-1008/m1.kicad_pcb),
    whose states stay beside it. Its by-products still go to the design's
    build/pcb, but its before-copies landed there as strays named for the
    run's step boards, m1_vias.before-via among hub.before-pour."""
    p = path.resolve()
    if p.parent.name != "pcb" and any(q.name == "pcb" and q.parent.name == "build" for q in p.parents):
        return p.parent
    return _work(path)


def _load(path: Path):
    """The KiCad board, through pcb.kicad."""
    if path.suffix.lower() != ".kicad_pcb":
        raise SystemExit(f"{path.name}: not a KiCad board (.kicad_pcb)")
    from . import kicad
    return kicad.load(path)


def _rsvg() -> str | None:
    """rsvg-convert, for a PNG beside each SVG a verb draws; None under
    PCB_NO_PNG=1, which the build's test run sets: nothing there reads the
    pictures, and each one is a process launch (55 per run, ~20 s)."""
    import os
    return None if os.environ.get("PCB_NO_PNG") == "1" else shutil.which("rsvg-convert")


def _keep(file: Path, verb: str) -> Path:
    """The board before this verb touched it: build/pcb/NAME.before-<verb><suffix>,
    one per verb, overwritten by the next run of it. A state worth more
    than one run is `pcb keep`."""
    dst = _states(file) / f"{file.stem}.before-{verb}{file.suffix}"
    shutil.copyfile(file, dst)
    return dst


def _blocks(file: Path, quiet: bool = False) -> dict:
    """build/pcb/blocks.json, and on a KiCad board the file's groups
    first: a regroup in KiCad reaches the block map here, and the map
    is rewritten when it differs. A part in no group keeps a one-part
    block that names it, else is a block of its own. Every pcb verb
    reads the board fresh, so an edit made in KiCad is always seen."""
    import json
    bf = _work(file) / "blocks.json"
    data = json.loads(bf.read_text()) if bf.exists() else {}
    if file.suffix.lower() != ".kicad_pcb":
        return data
    from . import kicad
    b = kicad.load(file)
    # a mounting hole is in no block: it goes with the outline (svf:
    # every put after the ears printed "H1 new ... H4 new")
    holes = {c.ref for c in b.components if c.mounting}
    old = {n: [r for r in refs if r not in holes] for n, refs in data.get("blocks", {}).items()}
    old = {n: refs for n, refs in old.items() if refs}
    new = {n: [r for r in refs if r not in holes] for n, refs in kicad.groups(file).items()}
    new = {n: refs for n, refs in new.items() if refs}
    grouped = {r for refs in new.values() for r in refs}
    # a part in no group keeps the home the map already gives it; only when
    # that home is itself a group on the board, and left the part out, did
    # regroup it by hand, and then the board wins. The test board's 48 named
    # blocks were never KiCad groups, so every part fell to a block of its
    # own and the map went to 150 singletons, twice in one night
    on_board = set(new)
    home_of = {r: n for n, refs in old.items() for r in refs}
    for comp in b.components:
        if comp.ref in grouped or comp.ref in holes:
            continue
        home = home_of.get(comp.ref)
        if home is None or home in on_board:
            home = comp.ref
        new.setdefault(home, []).append(comp.ref)
    if set(new) == set(old) and all(set(new[n]) == set(old[n]) for n in new):
        return data                                # KiCad sorts members by uuid: the sets are what changed, or did not
    new = {n: [r for r in old.get(n, []) if r in refs] + [r for r in refs if r not in old.get(n, [])] for n, refs in new.items()}   # the map's own order, kept
    lines = []
    for name in list(old) + [n for n in new if n not in old]:
        a, z = set(old.get(name, [])), set(new.get(name, []))
        if a == z:
            continue
        if not z:
            lines.append(f"{name} gone")
        else:
            lines.append(f"{name}: " + " ".join(sorted(f"+{r}" for r in z - a) + sorted(f"-{r}" for r in a - z)) if a else f"{name} new: " + " ".join(new[name]))
    data["blocks"] = new
    bf.parent.mkdir(parents=True, exist_ok=True)
    bf.write_text(json.dumps(data, indent=1))
    # with no map before, every block read "new:", and on the sensor node
    # that was taken for update re-placing 21 parts; the 21 were --swap
    if not quiet:
        print(f"  blocks.json rewritten from the board's groups: " + "; ".join(lines) if old else
              f"  blocks.json written from the board's groups, none before: {len(new)} blocks")
    return data


def _blocks_cmd(a) -> int:
    if getattr(a, "group", None):
        if a.file.suffix.lower() != ".kicad_pcb" or len(a.group) < 2:
            print("pcb blocks BOARD.kicad_pcb --group NAME REF ...", file=sys.stderr)
            return 2
        from . import kicad
        _keep(a.file, "group")
        missing = kicad.set_group(a.file, a.group[0], a.group[1:])
        if missing:
            print(f"pcb blocks --group: not on the board: {' '.join(missing)}; nothing written", file=sys.stderr)
            return 2
        print(f"  {a.group[0]}: {' '.join(a.group[1:])}, one group on the board")
        print(f"undo: pcb back {a.file} before-group")
    data = _blocks(a.file)
    for name, refs in data.get("blocks", {}).items():
        print(f"  {name:12} " + " ".join(refs))
    if data.get("power"):
        print("  power: " + " ".join(data["power"]))
    if data.get("connectors"):
        print("  connectors: " + " ".join(data["connectors"]))
    print(_work(a.file) / "blocks.json")
    return 0


_DRC_QUOTED = ("clearance", "shorting_items", "track_dangling", "via_in_pad")   # the kinds a copper pass is judged by; the rest are counted


def _vias_in_pads(board: Path) -> list[str]:
    """Every via whose centre sits in a pad's metal, but for a thermal via:
    same net, in a surface pad of 2 mm2 or more (an exposed pad, where
    pcb ground puts them). Via-in-pad is not taken here (the autorouter
    put two in the dock's ESP32), and a via a through pad landed on
    is a short KiCad's DRC renames away, so a through pad is never exempt."""
    if board.suffix.lower() != ".kicad_pcb":
        return []
    from . import kicad, near as N
    from .route import inside
    it = N.items(kicad.load(board))
    pads = [i for i in it if i.kind == "pad"]
    out = []
    for v in (i for i in it if i.kind == "via"):
        (x, y), _ = v.segs[0]
        for p in pads:
            if inside(x, y, p.poly):
                area = abs(sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(p.poly, p.poly[1:] + p.poly[:1]))) / 2
                if v.net == p.net and len(p.layers) == 1 and area >= 2.0:
                    continue                    # a thermal via in an exposed pad
                out.append(f"Via [{v.net}] at ({x:.2f}, {y:.2f}) inside pad {p.name} [{p.net}]; pcb strip BOARD --at {x:.2f},{y:.2f} takes it off")
    return out


def _vias_in_ep(board: Path) -> dict[str, int]:
    """{pad: count} of the open vias under solder paste: a same-net via whose copper reaches into a
    pad's paste opening (kicad.vias_in_paste). pcb thermal
    cuts an exposed pad's paste into windows clear of its vias, so its own vias are not
    here; a via laid in a pasted pad after it, or a pad thermal was never run on, is."""
    if board.suffix.lower() != ".kicad_pcb" or not board.exists():
        return {}
    from . import kicad
    return kicad.vias_in_paste(board)


def _ep_vias_said(board: Path) -> str:
    """The line every clean word carries when the board has open vias under a pad's paste."""
    ep = _vias_in_ep(board)
    if not ep:
        return ""
    n = sum(ep.values())
    refs = sorted({p.split(".")[0] for p in ep})
    return (f"via-in-paste: {n} open via(s) under the paste of {', '.join(f'{p} ({k})' for p, k in sorted(ep.items()))}: "
            f"an error, the solder wicking down their barrels (KiCad's DRC passes them, "
            f"pcb fab refuses them); pcb thermal BOARD {' '.join(refs)} cuts the paste "
            f"into windows clear of them, or pcb strip BOARD --at X,Y takes one off")


def _parity_names(board: Path) -> list[str]:
    """The nets the board carries under the circuit file's name where the sheet beside it has KiCad's
    own (Net-(D1-Pad1)): kicad-cli's --schematic-parity reads each pad of them as a net_conflict, and
    `pcb drc` neither runs it by default nor counts them when --parity is on, since the circuit file
    named them (kicad._name_nets). Said as a warning, with the names, so a fab check run on parity is
    no surprise (buttons r2: LED_A and BOOT_DN, 4 conflicts the house DRC never showed)."""
    sheet = board.with_suffix(".kicad_sch")
    if board.suffix.lower() != ".kicad_pcb" or not sheet.exists():
        return []
    from . import kicad
    try:
        renamed = kicad.netlist(sheet).renamed
    except SystemExit:
        return []
    text = board.read_text(encoding="utf-8", errors="replace")
    on = {k: v for k, v in renamed.items() if f'"{v}"' in text}
    if not on:
        return []
    return [f"  warning  name parity: {len(on)} net(s) carry the circuit file's name where the sheet has KiCad's own, "
            f"expected renames, the same pads: " + ", ".join(f"{v} = {k}" for k, v in sorted(on.items(), key=lambda kv: kv[1])[:6])
            + (" ..." if len(on) > 6 else "")
            + "; kicad-cli --schematic-parity calls each pad a net_conflict, a label on the sheet ends it"]


def _tracks_on_pads(board: Path) -> list[str]:
    """Every track whose copper touches a pad of another net on its layer.
    An N/C pad's net is `unconnected-(REF-PadN)`, so it belongs to no
    track. `put` stretched a tuck stub on the carrier into a diagonal over
    U4's N/C pin, and autoroute kept it as read-only input copper."""
    return [line for _, _, line in _track_pad_hits(board)]


def _track_pad_hits(board: Path, b=None) -> list[tuple[str, str, str]]:
    """_tracks_on_pads as (track net, pad, line): `put` keys on the first
    two, since a track carried whole has new coordinates in its line. `b`:
    the board as loaded, when the caller holds it (read, not changed)."""
    if board.suffix.lower() != ".kicad_pcb":
        return []
    import math
    from . import kicad, near as N
    b = kicad.load(board) if b is None else b
    lay_of = {"Top": (0,), "Bottom": (1,), "Both": (0, 1)}
    pads = []
    for c in b.components:
        for p in c.pads:
            st, name, net = p.style, f"{c.ref}.{p.number}", b.nets.get(p.net, "-")
            w, h = st.width, st.height or st.width
            if st.shape in ("Ellipse", "Obround"):
                # its centre line swept by half its short side: near's
                # rectangle for one put a VBUS_C track 0.18 mm off J2's
                # shell tab on the tab
                dx, dy = (max(w - h, 0.0) / 2, 0.0) if w >= h else (0.0, (h - w) / 2)
                ca, sa = math.cos(p.angle), math.sin(p.angle)
                ends = ((p.x - dx * ca + dy * sa, p.y - dx * sa - dy * ca), (p.x + dx * ca - dy * sa, p.y + dx * sa + dy * ca))
                pads.append(N.Item("pad", name, net, lay_of[p.side], [ends], min(w, h) / 2))
            else:                               # a roundrect stays square-cornered: the loader drops its ratio
                pads.append(N._poly_item("pad", name, net, lay_of[p.side], N._pad_outline(p)))
    # Pads by the 2 mm cells their boxes cover: a track is held only to the
    # pads of the cells its own box covers, the same pairs N.gap would call
    # touching. Every track against every pad was 28 million gaps on a
    # 547-part routed board, four fifths of a `put`.
    def box(i):
        xs = [q[0] for s in i.segs for q in s]
        ys = [q[1] for s in i.segs for q in s]
        return min(xs) - i.r, min(ys) - i.r, max(xs) + i.r, max(ys) + i.r

    def cells(bx):
        return ((cx, cy) for cx in range(int(bx[0] // 2), int(bx[2] // 2) + 1)
                for cy in range(int(bx[1] // 2), int(bx[3] // 2) + 1))

    grid: dict = {}
    for n, p in enumerate(pads):
        for c in cells(box(p)):
            grid.setdefault(c, []).append(n)
    out = []
    for t in (i for i in N.items(b) if i.kind == "track"):
        for n in sorted({n for c in cells(box(t)) for n in grid.get(c, ())}):
            p = pads[n]
            if t.net != p.net and t.layers[0] in p.layers and N.gap(t, p) == 0.0:
                (ax, ay), (bx, by) = t.segs[0]
                out.append((t.net, p.name, f"Track [{t.net}] {t.where} over pad {p.name} [{p.net}]; "
                            f"pcb strip BOARD --at {(ax + bx) / 2:.3f},{(ay + by) / 2:.3f} takes it off"))
    return out


def cmd_nets(a) -> int:
    import json
    from . import netcheck
    if a.renet:
        _keep(Path(a.file), "renet")
    if a.since or a.final:
        return _nets_step(a)
    res = netcheck.check(Path(a.file), renet=a.renet)
    # the islands held to KiCad's DRC on a filled copy: an unrouted pad is never "complete" (SHT40 breakout)
    from . import kicad
    viol, why = kicad.drc_filled(Path(a.file))
    netcheck.overrule(res, viol)
    print("\n".join(netcheck.lines(res)))
    if why:
        print(f"  KiCad's DRC did not run ({why}): the verdicts are the islands' alone")
    from . import reroute
    apart = sorted(nm for nm, r in res.items() if not nm.startswith("__") and r["verdict"] in ("incomplete", "unrouted"))
    if apart and reroute.has_tracks(Path(a.file)):
        print(f"next: {reroute.command(Path(a.file), apart)}  (those nets lifted and routed again, every other net kept)")
    if a.o:
        Path(a.o).write_text(json.dumps(res, indent=1))
    return 0


def _short_lines(fails: list[str], viol) -> list[str]:
    """A short a step laid: KiCad's items with where they sit."""
    if not any(f.startswith("short ") for f in fails):
        return []
    return [f"  short: {U.kicad_text(t)}" for sev, t_, t in viol if t_ == "shorting_items"]


def _nets_step(a) -> int:
    """pcb nets AFTER --since BEFORE [--final]: one step's copper judged. thermo: a router laid a
    USB_DM via on a SWDIO track and its summary said every net routed. KiCad's DRC is run unfilled
    beside the islands, for the counts; the islands are the verdict."""
    import collections
    import json
    from . import kicad, netcheck
    after = Path(a.file)
    res = netcheck.verdicts(after)
    before = netcheck.verdicts(Path(a.since)) if a.since else None
    # the final board's count is pcb drc's: pours refilled first (and the board saved filled), vias in pads
    # counted (relay-2ch: "final: clean (drc: 6 clearance)" where pcb drc read 0, the cleanup having
    # moved tracks under a fill made before it). A step board carries no pour, so it is counted as it is
    in_pad = _vias_in_pads(after) if a.final else []
    viol, _why = kicad.drc(after, parity=False, refill=a.final)
    viol = [("error", "via_in_pad", t) for t in in_pad] + list(viol)
    if a.final:
        # an unrouted pad DRC finds on the filled final board fails it, whatever the islands say (SHT40
        # breakout route-4: "final: clean", "every step clean", rc=0 over U1.4 GND open under a pour keepout)
        res = netcheck.overrule(json.loads(json.dumps(res)), viol)
    fails, ripped = netcheck.judge(res, before, final=a.final, block=getattr(a, "block", False))
    if a.final and res.get("__drc_open__"):
        fails += [f"unrouted (KiCad's DRC): {t}" for t in res["__drc_open__"]]
    kinds = collections.Counter(t for sev, t, _ in viol if sev == "error" and t != "unconnected_items")
    drc = ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) or "no error"
    name = a.step or after.stem
    later = f"; no longer joined: {' '.join(ripped)} (pcb nets --final fails them)" if ripped else ""
    # a run the cleanup tried to shorten and could not (pcb cleanup records what it declined): a finding
    # for the copper look, never a failed step; the look rules on it (sensor-mcu: four route runs
    # FAILED on a connected, DRC-clean board the copper reviewer passed)
    stuck = []
    if a.final:
        from . import cleanup
        _st, dt = cleanup.left_items(after)
        got = cleanup._left_file(after).get(cleanup.copper_hash(after))      # this copper's own record, never a namesake's
        gone = set(got["left"]) if isinstance(got, dict) else set()
        stuck = [d for d in dt if d["key"] in gone]
    look = [l.replace("placement: ", "look: ", 1).replace(". The fix is a part moved:", "; if the copper look calls it ugly, a part moved:")
            for l in netcheck.placement(after, res, [], stuck, moves_on=a.placement)]
    # a classed net necked under its class width (relay-2ch: a 3 mm CONTACT net at 0.2 mm for 20 mm)
    thin = netcheck.thin_lines(after) if a.final else []
    look += thin
    if fails:
        print(f"{name}: FAILED: " + "; ".join(fails) + f" (drc: {drc}{later})")
        for line in _short_lines(fails, viol):
            print(line)
        opens = [n for n in res if not n.startswith("__") and any(f.startswith(f"open {n} ") for f in fails)]
        for line in netcheck.placement(after, res, opens, moves_on=a.placement) + look:
            print(line)
        return 1
    # a net still apart is not clean, and is named, though only the final check fails it (SHT40 r2, slab-g474)
    opens = [n for n, r in res.items() if not n.startswith("__") and r["verdict"] in ("incomplete", "unrouted")]
    word = "open: " + ", ".join(f"{n} ({res[n]['unrouted']} gap(s))" for n in opens) if opens and not a.final else "clean"
    # clean by KiCad is not clean: it passes an open via under a pad's paste (buttons r2)
    ep = _vias_in_ep(after) if a.final else {}
    print(f"{name}: {word} (drc: {drc}{later})"
          + (f"; {sum(ep.values())} open via(s) under the paste of {' '.join(sorted(ep))}" if ep else "")
          + (f"; {len(stuck)} detour(s) for the copper look" if stuck else "")
          + (f"; {len(thin)} net(s) under their class width for the copper look" if thin else ""))
    for line in look:
        print(line)
    return 0


def drc_report(board: Path, parity: bool = False, refill: bool = False, quote_all: bool = False) -> tuple[list[str], dict, int]:
    """KiCad's DRC as the copper loop reads it: errors by kind,
    the clearance, short and dangling findings quoted in full,
    unconnected_items as one count. The lines, the same as plain data,
    and how many findings were quoted."""
    import collections
    from . import kicad
    # checked before KiCad runs: a refill saves the board, and KiCad renames a
    # via swallowed by a pad to the pad's net, so its DRC never sees it (the
    # dock's GND stitching via under J4's tip switch)
    in_pad = _vias_in_pads(board)
    # an open via under a pad's paste is an error, not a remark: the stencil prints solder on its barrel and
    # the joint wicks down it, and a board that passed with the line beside 0 errors went to fab (Tally, 12/18)
    ep = _vias_in_ep(board)
    viol, why = kicad.drc(board, parity=parity, refill=refill)
    viol = ([("error", "via_in_pad", t) for t in in_pad]
            + [("error", "via_in_paste", f"open via under the paste of {pad}") for pad, n in sorted(ep.items()) for _ in range(n)]
            + list(viol))
    if why:
        return [f"  kicad: {why}"], {"board": str(board), "ran": False, "why": why, "counts": [], "findings": []}, 0
    # copper closer to copper than the board's minimum, whatever the nets: KiCad measures clearance between
    # different nets only, and a fab's gerber check knows no nets (the interface, 12/21: "minimum trace gap
    # cannot be less than 0.127mm" on a board with 0 errors). Read after KiCad's run, so on the fill it judged.
    # Reported, not an error: that fab's advanced check took the board with its same-net gaps
    from . import gaps as _gaps
    try:
        gap = _gaps.find(board)
        gap["board"] = str(board)
        gap_line = _gaps.drc_line(gap)
    except SystemExit as e:                       # no shapely in this Python
        gap, gap_line = None, f"copper gaps: NOT CHECKED: {e}"
    counts = collections.Counter((sev, typ) for sev, typ, _ in viol)
    lines = []
    for (sev, typ), n in sorted(counts.items(), key=lambda kv: (kv[0][0] != "error", -kv[1], kv[0][1])):
        lines.append(f"  {sev:8} {typ:26} {n:4}" + ("   unrouted" if typ == "unconnected_items" else ""))
    quoted = [(s, t, x) for s, t, x in viol if quote_all or (s == "error" and t in _DRC_QUOTED)]
    for sev, typ, txt in quoted:
        lines.append(f"  {typ}: {U.kicad_text(txt)}")
    errs = sum(n for (s, t), n in counts.items() if s == "error" and t != "unconnected_items")
    warns = sum(n for (s, _), n in counts.items() if s != "error")
    opens = [x for s, t, x in viol if t == "unconnected_items"]
    if opens:
        # the unrouted first, never a footnote (SHT40 breakout: "0 error(s) besides the unrouted" over a
        # sensor's only ground pin open); each one named, a board with any is not done
        lines.insert(0, f"  UNROUTED: {len(opens)} connection(s) KiCad finds open; the board is not connected:")
        for i, x in enumerate(opens[:8]):
            lines.insert(1 + i, f"    {U.kicad_text(x)}")
        if len(opens) > 8:
            lines.insert(9, f"    ... and {len(opens) - 8} more")
    said = _ep_vias_said(board)
    if said:
        lines.append(f"  {said}")
    lines.append("  " + gap_line)
    lines.append((f"  {len(opens)} unrouted, then " if opens else "  ")
                 + f"{errs} error(s) besides the unrouted, {warns} warning(s); {len(quoted)} quoted"
                 + (f"; {sum(ep.values())} of the errors the open vias under paste above, which KiCad's DRC passes" if ep else ""))
    data = {"board": str(board), "ran": True, "parity": parity, "refill": refill,
            "counts": [{"severity": s, "type": t, "n": n} for (s, t), n in sorted(counts.items())],
            "findings": [{"severity": s, "type": t, "text": x} for s, t, x in viol], "gaps": gap}
    return lines, data, len(quoted)


def _the_sheet(sheet: Path, pj, review) -> None:
    """update takes the sheet sch promotes, by that path and no other. On
    the faders a builder pointed it at build/sch's staged build by
    hand, round a gate that waited on tiles the change never touched; the
    gate is the change's now (_change_gate), and the way round it is shut."""
    live = pj.sheet("kicad")
    here = Path(sheet).resolve()
    if here.is_relative_to(pj.work.resolve()):
        raise SystemExit(f"{sheet}: refused, that is the staged build in build/sch, a sheet nobody has signed. "
                         f"pcb update {live} takes the promoted sheet and carries the staged build's changes onto the "
                         f"board once every tile they touch is signed ({review.call(pj.root)}); the open tiles the "
                         f"change does not touch do not block it")
    if here != live.resolve():
        raise SystemExit(f"{sheet}: refused, not {pj.name}'s sheet: the board takes {live}, the one sch promotes "
                         f"when the tiles are signed; a copy elsewhere carries no signature")


def _change_gate(a, pj, review, board: Path, staged: Path | None) -> None:
    """The sheet's gate on the board: a change reaches the
    board once every tile it touched is signed; open tiles it did not touch
    stay open, printed under a loud header, and do not block. The change is
    the staged build against the promoted sheet, and the tiles it touched
    are worked out by sch from its own record (review.change_gate). A
    staged build that passes is promoted here, marked handed over; a
    promoted sheet sch did not promote on a signature (sch tidy's hand-over,
    a copy or a save by hand) is gated whole, through seed's door: pcb seed
    --open's seeded-open.txt or --open (relay-2ch)."""
    live = pj.sheet("kicad")
    signed, why = review.baseline(pj, live)
    seeded_open = board.parent / "seeded-open.txt"
    if not signed:
        bad = review.gate(pj)
        if bad and not (getattr(a, "open", False) or seeded_open.exists()):
            raise SystemExit(f"{live.name}: NOT DONE — {why}; the drafter looks first: {review.call(pj.root)}, then rebuild:\n  "
                             + "\n  ".join(bad) + "\n  (pcb update --open updates it anyway, as pcb seed --open seeds)")
        if bad:
            print(f"update --open: {live.name} is not a signed sheet ({why})"
                  + ("" if not seeded_open.exists() else f"; the board was seeded open: {seeded_open}"))
    new = None
    if staged is not None and staged.stat().st_mtime > live.stat().st_mtime + 60 \
            and staged.read_bytes() != live.read_bytes():
        new = staged
    g = review.change_gate(pj, live, new)
    if g["blocking"]:
        raise SystemExit(f"{live.name}: NOT DONE — the staged build {new} changes {len(g['blocking'])} tile(s) the drafter has "
                         f"not signed, and a change reaches the board once every tile it touched is signed: "
                         f"{review.call(pj.root)}, then sch build docs/{pj.name}.txt --for kicad and pcb update again:\n  "
                         + "\n  ".join(g["blocking"])
                         + (f"\n  ({len(g['untouched'])} open tile(s) the change did not touch do not block it)" if g["untouched"] else ""))
    if new is not None:
        import datetime
        from sch import cli as scli
        from sch.tidy import MARK
        fails = [ln.strip() for ln in pj.report.read_text(errors="replace").splitlines() if ln.startswith("FAIL")] \
            if pj.report.exists() else []
        if fails:
            raise SystemExit(f"{live.name}: NOT DONE — the staged build {new} failed its checks, and no look carries a "
                             f"failing sheet onto the board: fix the circuit file, sch build docs/{pj.name}.txt --for kicad:\n  "
                             + "\n  ".join(fails[:10]))
        names = [u.split(":")[0] for u in g["untouched"]]
        scli._promote(pj, new, by="pcb update", still_open=names)
        if not names and (pj.work / MARK).exists():
            (pj.work / MARK).unlink()
        if names:
            (pj.work / MARK).write_text(
                f"kicad/{live.name} was handed over by pcb update on {datetime.date.today():%Y-%m-%d}: every tile its change "
                f"touched was signed, {len(names)} it did not touch still open.\n"
                f"Open: {', '.join(names)}\nThe drafter looks at them ({review.call(pj.root)}); a build that passes removes this file.\n")
        print(f"  carried the staged build onto {live}: every tile the change touched is signed: "
              + (", ".join(sorted(g["touched"])) or "none (the parts and nets as they were)"))
        for u in g["untiled"]:
            print(f"  also changed, in no tile: {u}")
    if g["untouched"]:
        print("\n  " + "=" * 72)
        print(f"  OPEN TILES ({len(g['untouched'])}): NOT SIGNED. The change did not touch them, so they do not block\n"
              f"  the board, but the drafter still owes each a look: {review.call(pj.root)}")
        print("  " + "=" * 72)
        for u in g["untouched"]:
            print(f"  OPEN  {u}")
        print("  " + "=" * 72 + "\n")


def _update(a) -> int:
    """The sheet's changes onto the KiCad board beside it: KiCad's Update
    PCB from Schematic, driven from the promoted sheet, reported, with a
    before-copy. The gate is seed's; the tail is seed's too: blocks.json
    from the groups, DRC with parity, the look."""
    from . import kicad
    if a.sheet.suffix.lower() != ".kicad_sch":
        raise SystemExit("update is from a KiCad sheet onto the KiCad board beside it")
    try:
        import importlib
        sch_project = importlib.import_module("sch.project").project
        review = importlib.import_module("sch.review")
    except ImportError:
        sch_project = review = None
    pj = sch_project(Path(a.sheet).resolve()) if sch_project else None
    layout = pj.layout if pj and pj.layout.exists() else None
    if pj and review is not None and layout and pj.tiles.exists() and not _replayed(layout):
        _the_sheet(a.sheet, pj, review)
    board = a.board or a.sheet.with_suffix(".kicad_pcb")
    if not board.exists():
        raise SystemExit(f"no board {board}; pcb seed {a.sheet.name} makes the first one")
    # a review filed but not rebuilt leaves the new sheet staged in build/sch and the old one
    # here: two motor boards were routed on a day-old pin map that way
    try:
        staged = importlib.import_module("sch.status")._staged(pj, "kicad") if pj else None
    except (ImportError, AttributeError):
        staged = None
    if pj and review is not None and layout and pj.tiles.exists() and not _replayed(layout):
        _change_gate(a, pj, review, board, staged)
    elif staged is not None and staged.stat().st_mtime > a.sheet.stat().st_mtime + 60:
        raise SystemExit(f"{a.sheet.name} is older than the staged build {staged}: "
                         f"sch build docs/{pj.name}.txt --for kicad promotes it, then update")
    swap = True if a.swap == [] else set(a.swap) if a.swap else False
    rep = kicad.update(a.sheet, board, board, layout, remove=a.remove, before=lambda: _keep(board, "update"), swap=swap)
    for ref, (x, y), where in rep["added"]:
        print(f"  + {ref} at ({x:.2f}, {y:.2f}) {where}")
    for ref in rep.get("inplace", []):
        print(f"  ~ {ref} swapped in place: " + ("redrawn about a new origin: its anchor moved so every pad stands where it stood"
                                                 if ref in rep.get("shifted", {}) else
                                                 "a new footprint where the old one stood; its tracks may miss the pads, DRC says which"
                                                 if ref in rep.get("swapped", []) else "the new footprint has the old one's pads, so it stands where it stood, tracks on"))
    for ref in rep["removed"]:
        print(f"  - {ref} removed")
    if rep["dropped"]:
        print(f"  {rep['dropped']} dangling track(s) dropped with them")
    for ref in rep["gone"]:
        print(f"  ? {ref}: on the board, not on the sheet; --remove takes it off")
    for line in rep["pads"]:
        print(f"  net {line}")
    if rep["nets_new"]:
        print("  new nets: " + " ".join(rep["nets_new"]))
    if rep["fields"]:
        print(f"  {len(rep['fields'])} field(s) refreshed: " + " ".join(rep["fields"][:8]) + (" ..." if len(rep["fields"]) > 8 else ""))
    if rep["paths"]:
        print("  sheet path restamped on: " + " ".join(rep["paths"]))
    if rep.get("uuids"):
        print(f"  {rep['uuids']} uuid(s) the board carried twice inside its footprints made unique")
    if rep.get("retyped"):
        ty = rep.get("types", {})
        print(f"  {rep['retyped']} pad pin name(s) and type(s) refreshed; types: {ty.get('pins.md', 0)} pads from pins.md, {ty.get('symbol', 0)} from the symbols")
    if rep.get("dnp"):
        print("  DNP from the sheet: " + " ".join(rep["dnp"]))
    if rep.get("holes"):
        print("  holes from the sheet: " + " ".join(rep["holes"]))
    for n in rep["notes"]:
        print(f"  {n}")
    if not (rep["added"] or rep["removed"] or rep["pads"] or rep["nets_new"] or rep["fields"] or rep.get("retyped") or rep.get("dnp") or rep.get("holes")):
        print("  the board already matches the sheet")
    _net_classes(a.sheet, board, pj)
    _blocks(board)
    # KiCad reads the floors out of the project beside the board. A project
    # with none is judged at KiCad's own 0.2 mm, and routed 0.1778 mm copper
    # comes back as thirty track_width errors
    if not kicad.floors(board.with_suffix(".kicad_pro")):
        print(f"  {board.stem}.kicad_pro carries no copper floors: the DRC below is KiCad's minimums, not the fab's; "
              f"pcb rules {board} --template jlc-2layer writes them")
    # refilled first: a routed board's pours were filled at another clearance, and
    # counted at the circuit's they came back as 207 clearance errors that were the fill's (thermo)
    viol, why = kicad.drc(board, refill=True)
    if why:
        print(f"  kicad: {why}")
    else:
        for line in _drc_lines(viol):
            print(line)
    # the nets the sheet draws as wire alone, which KiCad names after a pin: the board carries the
    # circuit's name, KiCad's parity lists each pad (26 lines on thermo), the DRC above reads them as one
    renamed = kicad.netlist(a.sheet).renamed if not why else {}
    if renamed:
        print(f"  name parity: {len(renamed)} net(s) the sheet names after a pin carry the circuit's name on the board, "
              f"read as one net here (KiCad's own parity check lists their pads): "
              + ", ".join(f"{k} = {v}" for k, v in sorted(renamed.items())[:4]) + (" ..." if len(renamed) > 4 else ""))
    png = _work(board) / "tiles" / "look-board.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    if kicad.render(board, png):
        print(png)
    print(board)
    return 0


# House silk: every reference label 40 x 40 mil (1.016 mm) in Helvetica,
# beside its own part (labels.py); pin names and the board name in the same face at
# their own sizes. silk moves only the refs it is named (or --all, --crowded). A block's
# labels are placed with the block: review.placement_refused holds the placement look
# until every shown label stands clear.
SILK_SIZE = 1.016
SILK_FONT = "Helvetica"
NAME_SIZE = 1.27


def _layout_look(board, copper: bool = False) -> str:
    """The layout agent's look as a gate line names it: the sch MCP's pcb_review by ToolSearch, and the
    same call from a shell (sch.review.tool_call)."""
    from sch.review import tool_call
    return tool_call("pcb_review", board=str(board), **({"copper": True} if copper else {}))


def _review(a) -> int:
    """The board's look (review.py), placement or --copper: the packet, or the layout agent's report filed."""
    from . import review as RV
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("review is for a KiCad board")
    b = _load(a.file)
    kind = "copper" if a.copper else "board"
    again = _layout_look(a.file, a.copper)
    if a.from_file:
        text = sys.stdin.read() if a.from_file == "-" else Path(a.from_file).read_text()
        ok, msg = RV.file_answers(a.file, b, text, True, kind)
        print(("" if ok else "refused: ") + msg)
        st, why = RV.state(a.file, b, kind)
        if ok and st != "fresh":
            print(f"{st}: {why}")
        if ok and a.copper and st != "fresh" and RV.by_look(a.file, b):
            again = f"pcb review {a.file} --copper lists the looks; " + again
        done = f"pcb fab {a.file}" if a.copper else f"the route, by {ROUTING}"
        if not ok:
            nxt = again
        elif st == "fresh":
            nxt = done
        else:
            nxt = f"apply the {'fix' if a.copper else 'move'}, then {again}"
        print(f"next: {nxt}")
        return 0 if ok else 1
    if a.copper and (no := RV.copper_refused(a.file, b)):
        raise SystemExit(f"review --copper refused: {no}")
    looks = RV.by_look(a.file, b) if a.copper else []
    look = RV.find_look(looks, a.look) if getattr(a, "look", None) else None
    if getattr(a, "look", None) and look is None:
        raise SystemExit(f"review refused: --look {a.look}: " + (f"the looks of this copper are {', '.join(l.id for l in looks)}" if looks else
                         "this board's copper is one look" if a.copper else "--look is one look of the copper (--copper)")
                         + ("" if looks or not a.copper else ": fewer than two blocks on it (pcb blocks), or signed as one look and unchanged since"))
    if looks and look is None:
        # the copper of a board with blocks is never one look: the list, and what is looked at next
        print(RV.looks_table(a.file, b, looks))
        for old in (_work(a.file) / "tiles").glob("review-copper*"):
            if old.is_file() and old.suffix in (".png", ".svg"):
                old.unlink()                     # the whole board's packet, drawn before the copper was looked at by block
        due = [l.id for l in looks if RV.wants_look(a.file, b, l)]
        st, _why = RV.state(a.file, b, "copper")
        if st == "fresh":
            print(f"next: pcb fab {a.file}")
        elif due:
            print(f"next: {again} looks at {len(due)}, each its own look: {', '.join(due)}; one look's packet: pcb review {a.file} --copper --look ID")
        else:
            print(f"next: apply each open look's fixes; a look is looked at again when its own copper changes ({again}); "
                  f"a look the author accepts as it is: pcb accept {a.file} --copper --look ID --words \"...\"")
        return 0 if st == "fresh" else 1
    if not a.copper and RV.state(a.file, b, "board")[0] != "fresh" \
            and (no := RV.placement_refused(a.file, bool(staged(a.file, b)) or len(b.outline) < 3)):
        raise SystemExit(f"review refused: {no}")
    clip, _name = _window(b, None)
    # a block staged alone has no outline yet: the placement look is cropped to its parts, so the eye
    # judges the island, not seed's empty placeholder (an ldo block, round 1: "outline --rect 16 11")
    island = "" if a.copper else staged(a.file, b)
    # a board with no outline at all is an island too (hbridge: its packet came at
    # 10 px/mm, uncropped); and an island small inside its outline, the parts' box under a third of
    # the outline's, is cropped to its parts as well, the outline line kept (RV.packet's `cropped`)
    parts = [c for c in b.components if not c.mounting]
    if not a.copper and not island and parts and len(b.outline) < 3:
        island = "it has no outline at all"
    cropped = ""
    if parts and not a.copper and (island or len(b.outline) >= 3):
        xs, ys = [], []
        for c in parts:
            x0, y0, x1, y1 = c.bbox()
            xs += [x0, x1]; ys += [y0, y1]
        ox = [p[0] for p in b.outline]; oy = [p[1] for p in b.outline]
        small = bool(ox) and (max(xs) - min(xs)) * (max(ys) - min(ys)) < (max(ox) - min(ox)) * (max(oy) - min(oy)) / 3
        if island or small:
            clip = (min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0)
            if not island:
                cropped = (f"the picture is cropped to the parts, {max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f} mm, "
                           f"x {min(xs):.1f} to {max(xs):.1f}, y {min(ys):.1f} to {max(ys):.1f}: under a third of the outline's area")
    # a track's neck wants more than a part's place; an island of a few parts at 10 px/mm is a thumbnail
    px = min(30.0 if a.copper else (40.0 if island or cropped else 10.0), 2000.0 / max(1e-6, clip[2] - clip[0]))
    conv = _rsvg()

    def draw(name: str, title: str, layer=None, at=None, scale=None, of=None, **kw) -> Path:
        tile = _work(a.file) / "tiles" / f"{name}.svg"
        tile.parent.mkdir(parents=True, exist_ok=True)
        s_ = scale or px
        # every look starts from the plain picture, silk and all; a layer alone carries its pours and the
        # silk ghosted. Pours stacked in one picture over the plain view read as chaos; drawn by their
        # outline alone a ground plane read as none: so each layer with its pours is a picture of its own
        tile.write_text(to_svg(RV.window(of, at) if of is not None else b, at or clip, s_, f"{a.file.name}  {title}  {s_:g} px/mm",
                               list(b.guesses), layer=layer, ticks=True if at else None, **kw))
        png = tile.with_suffix(".png")
        if conv:
            subprocess.run([conv, str(tile), "-o", str(png)], check=False)
        return png if conv and png.exists() else tile
    facts = [f.strip() for f in (getattr(a, "fact", None) or []) if f.strip()]
    if a.copper and facts:
        # the copper look is the cold eye: nothing of the builder's reaches it
        print(f"  {len(facts)} fact(s) not passed: the copper look sees the board and what the circuit is, nothing else")
        facts = []
    rulings = RV.rulings_in(facts)
    facts = [f for f in facts if not RV.RULING.match(f)]
    if facts:
        print("Facts from the builder (facts, never a verdict):")
        for f in facts:
            print(f"  - {f}")
        print()
    if rulings:
        # thermo: the builder ruled VBUS_C stands; two rounds answered `fix first: nothing` and left it open
        print("Rulings from the builder on your findings. Answer each under your two lines, "
              "`ruling N: yes|no: <the reason>`: yes, the finding stands as ruled (then sign, or name a different move); "
              "no, it does not, and why:")
        for i, r in enumerate(rulings, 1):
            print(f"  ruling {i}: {r}")
        print()
    if look is not None:
        # one look of the copper: its own pictures in its own folder, so looks drawn at once do not touch each other's
        folder = f"copper-{look.id}"
        only = RV.only(b, look)                  # the tracks this look is of, and no other: no ratline is true of it
        if look.kind == "block":
            shots = [(draw(f"{folder}/{name}", cap, lay, at=at, scale=RV.CROP_PX, of=only, hide=("ratlines",)), cap)
                     for name, at, lay, cap in RV.look_crops(b, look)]
            scale = RV.CROP_PX
        else:
            at = look.clips[0]
            scale = min(30.0, 1500.0 / max(at[2] - at[0], at[3] - at[1]))
            tint = {l.name: l.refs for l in looks if l.kind == "block"}
            lays = sorted({q[2] for t in look.traces for p_, q in zip(t.points, t.points[1:]) if RV._seg_in(p_, q, at)} | {p_.layer for p_ in b.pours})
            shots = [(draw(f"{folder}/review-copper-{look.id}", look.what, at=at, scale=scale, of=only, blocks=tint, hide=("ratlines",)),
                      f"{look.what}, top and bottom")]
            shots += [(draw(f"{folder}/review-copper-{look.id}-{RV.layer_word(lay)}", f"{look.what}, {RV.layer_word(lay)}", lay, at=at, scale=scale,
                            of=only, hide=("ratlines",)), f"{RV.layer_word(lay)} alone") for lay in lays]
            if look.id != RV.BETWEEN:
                whole = min(30.0, 1500.0 / max(clip[2] - clip[0], clip[3] - clip[1]))
                shots.append((draw(f"{folder}/review-copper-board", "the board, between the blocks", at=clip, scale=whole, of=only, blocks=tint,
                                   hide=("ratlines",)), f"the whole board at {whole:.0f} px/mm, the same copper, for where this tile is"))
        keep = {p_.stem for p_, _cap in shots}
        for old in (_work(a.file) / "tiles" / folder).glob("*"):
            if old.stem not in keep and old.suffix in (".png", ".svg"):
                old.unlink()                     # a crop of this look as it was cut before
        print(RV.look_packet(a.file, b, look, shots[0][0], shots[1:], near_lines(a.file), stack=RV.stackup(a.file), px=scale))
        return 0 if RV.state(a.file, b, "copper", look)[0] == "fresh" else 1
    if a.copper:
        from . import kicad_render
        shot, why = kicad_render.render(a.file, _work(a.file) / "tiles" / "render-top.png")
        if why:
            print(f"  render: {why}")
        # the block map read as filed: _blocks() would rewrite it from this file's groups, and a review writes no state
        import json
        bf = _work(a.file) / "blocks.json"
        try:
            blocks = json.loads(bf.read_text()).get("blocks") if bf.exists() else None
        except ValueError:
            blocks = None
        plan = RV.copper_crops(b, blocks)
        crops = [(draw(name, cap, lay, at=at, scale=RV.CROP_PX), cap) for name, at, lay, cap in plan]
        keep = {"review-copper", "review-copper-top", "review-copper-bottom"} | {name for name, *_ in plan}
        for old in (_work(a.file) / "tiles").glob("review-copper-*"):
            if old.stem not in keep and old.suffix in (".png", ".svg"):
                old.unlink()                     # a crop of a block since renamed or split differently: not this packet's
        others = [(draw("review-copper-top", "top copper", 0), "top alone"), (draw("review-copper-bottom", "bottom copper", 1), "bottom alone")]
        # a 4-layer board's inner layers and what each is poured with: the eye that sees only top and bottom
        # reads the bottom pour as the board's only ground (dock-h503, 12/13: a solid In1 ground it could not see)
        stack = RV.stackup(a.file)
        if stack:
            keep |= {"review-copper-in1", "review-copper-in2"}
            others += [(draw("review-copper-in1", "inner layer 1 copper", 2), "inner layer 1 alone"),
                       (draw("review-copper-in2", "inner layer 2 copper", 3), "inner layer 2 alone")]
        if shot:
            others.append((shot, "the board as made, top, with its silk"))
        print(RV.cold_packet(a.file, b, draw("review-copper", "the board, plain"), others + crops, near_lines(a.file), stack=stack))
    else:
        print(RV.packet(a.file, b, draw("review-board", "placement"), near_lines(a.file), staged=island, cropped=cropped))
        for line in placement_findings(b):
            if not (island and line.startswith("OFF BOARD:")):
                print("    " + line)
    st, _why = RV.state(a.file, b, kind)
    return 0 if st == "fresh" else 1


def _render(a) -> int:
    """KiCad's render of one side (kicad_render.py), printed."""
    from . import kicad_render
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("render is for a KiCad board")
    from . import kicad as K
    K.say_machine("pcb render")
    w, h = (int(v) for v in a.size.lower().split("x"))
    png, why = kicad_render.render(a.file, a.o or _work(a.file) / "tiles" / f"render-{a.side}.png", a.side, w, h, a.fitted)
    if why:
        raise SystemExit(f"render refused: {why}")
    print(png)
    return 0


def _envelope(a) -> int:
    """The board's printable envelope (envelope.py), its report printed."""
    from . import envelope as E
    kind = a.file.suffix.lower()
    if kind not in (".kicad_pcb", ".step", ".stp"):
        raise SystemExit("envelope is for a KiCad board or a STEP assembly")
    if not a.file.exists():
        raise SystemExit(f"envelope: no file {a.file}")
    out = a.o or _work(a.file) / f"{a.file.stem}-envelope.step"
    thickness, refs = None, []
    src = a.file
    if kind == ".kicad_pcb":
        thickness, refs = E.board_facts(a.file)
        src = E.board_step(a.file, _work(a.file) / "envelope" / f"{a.file.stem}.step")
    r = E.envelope(src, out, a.body, a.gap, a.flat, thickness)
    have = {p.name for p in r.parts}
    bare = [x for x in refs if x not in have]
    if bare:
        r.notes.append(f"no 3D model on the board, so no block: {' '.join(bare)}")
    print("\n".join(r.lines()))
    return 0 if r.pieces == 1 else 1


def _fab(a) -> int:
    """JLC's upload set: gerber zip, assembly BOM and placement file, the render and the order notes, from the board."""
    from . import fab
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("fab is for a KiCad board or panel")
    from . import kicad as K
    K.say_machine("pcb fab")
    # a rule, not a review: --unreviewed and --unclean do not reach it (the author, 12/14)
    bodies = K.models_refusal(a.file)
    if bodies:
        raise SystemExit(f"fab refused: {bodies}")
    if not getattr(a, "any_silk", False):
        # a rule, not a review (12/14, "silk overlapping pads... tsk tsk!"): the part is moved off the pad
        # ("did you cut the silk ... instead of moving them?", the same day); --trim is for the part that cannot
        # move, --any-silk ships them as drawn
        from . import silktrim
        rep = silktrim.find(a.file)
        if silktrim.total(rep):
            raise SystemExit(f"fab refused: footprint silk on a pad, {silktrim.total(rep)} shape(s) on {len(rep)} part(s):\n"
                             + "\n".join(l.replace("BOARD", str(a.file)) for l in silktrim.lines(rep, False))
                             + f"\n  move the part off the pad first (pcb put, a relative line): the outline is the part's room, and a part that close is too close"
                             + f"\n  pcb silk {a.file} --trim   only for a part that cannot move: cuts its outline back 0.1 mm off the pads, on the board only"
                             + f"\n  pcb fab {a.file} --any-silk   makes the set with the silk as drawn")
    solid = K.solid_pours(a.file)
    if solid:
        # a rule, not a review: --unreviewed does not reach it
        raise SystemExit("fab refused: every pour meets its pads by thermal spokes; these do not: "
                         + "; ".join(f"{n} on {lay} ({mode})" for n, lay, mode in solid)
                         + f". pcb pour {a.file} --spokes sets them; vias stay solid")
    unsigned = []
    if not a.file.stem.endswith("panel"):
        from . import review as RV
        b = _load(a.file)
        for kind, what in (("board", "placement"), ("copper", "copper")):
            st, why = RV.state(a.file, b, kind)
            if st != "fresh":
                unsigned.append(f"the {what} is not signed ({st}: {why})")
    if unsigned and not getattr(a, "unreviewed", False):
        raise SystemExit(f"fab refused: {unsigned[0]}; the layout agent looks through the sch MCP: "
                         f"{_layout_look(a.file, 'copper' in unsigned[0])}; --unreviewed orders it anyway")
    # connected and DRC-clean, a rule apart from the review: --unreviewed does not reach it, --unclean does
    # (SHT40 breakout: an unsigned board with its sensor's GND pad open got a whole set and "next: upload")
    unclean = fab.check(a.file, panel=a.file.stem.endswith("panel"))
    if unclean and not getattr(a, "unclean", False):
        raise SystemExit(f"fab refused: the board is not clean: {'; '.join(unclean)}. pcb drc {a.file} names each one; "
                         f"--unclean makes the set anyway, and its order notes say it is not clean")
    out = a.out or (a.file.parent.parent / "fab" if a.file.parent.name == "kicad" else a.file.parent / "fab")
    fp = a.file.resolve()
    design = fp.parent.parent.name if fp.parent.name == "kicad" else fp.stem     # the dated design folder
    if fp.parent.name != "kicad":
        print(f"  named for the board file ({design}_*): a board outside DESIGN/kicad/ has no design folder to name it")
    rep = fab.write(a.file, out, {r for r in (a.dnp or "").replace(",", " ").split() if r}, fab.parse_subs(a.sub), design,
                    sourced={r for r in (getattr(a, "sourced", None) or "").replace(",", " ").split() if r})
    # a set ordered unsigned says so in its own folder, where whoever uploads it looks
    note = Path(out) / "UNREVIEWED.txt"
    if unsigned or unclean:
        note.write_text(f"Made with pcb fab {'--unreviewed ' if unsigned else ''}{'--unclean ' if unclean else ''}{time.strftime('%Y-%m-%d %H:%M')}:\n"
                        + "".join(f"  {u}\n" for u in unsigned) + "".join(f"  NOT CLEAN: {u}\n" for u in unclean))
        print(f"  {note}: this set was made " + " and ".join(w for w, on in (("unsigned", unsigned), ("NOT CLEAN", unclean)) if on))
    elif note.exists():
        note.unlink()
    print(f"  {rep['zip']}: pours filled on a copy first, {rep['pours']} pour(s), none empty")
    print(f"  {rep['bom']}: {rep['lines']} line(s), {rep['placed']} part(s) placed")
    print(f"  {rep['cpl']}")
    short = fab.stock(rep.get("bom_lines", []))
    if rep.get("sourced"):
        print(f"  global sourcing (BOM by part number, no LCSC): {'; '.join(rep['sourced'])}")
    print("  stock: " + ("every line in stock" if not short else "not checked"))
    for line in short:
        print(f"    {line}")
    if rep["tht"]:
        print(f"  through-hole, JLC hand-solders them at its THT rate: {' '.join(rep['tht'])}")
    if rep["skipped"]:
        print(f"  left off (dnp): {' '.join(rep['skipped'])}")
    for ref, old, new, comment in rep["subbed"]:
        print(f"  substituted: {ref} {old or '(none)'} -> {new} {comment}")
    if rep["unused_subs"]:
        print(f"  --sub named no part on this board: {' '.join(rep['unused_subs'])}")
    for k, what in (("missing", "no LCSC number, not in the BOM"),
                    ("not_lcsc", "LCSC field is no LCSC number, not in the BOM (file the part, or --sub REF=LCSC)"),
                    ("nopos", "not in KiCad's position export, not in the CPL")):
        if rep[k]:
            print(f"  {what}: {' '.join(rep[k])}")
    if rep.get("moved"):
        print(f"  CPL at the body centre, the panel-feature origin undone: {' '.join(rep['moved'])}")
    if rep.get("dropped"):
        print(f"  left out of the zip (JLC queries a comments layer): {' '.join(rep['dropped'])}")
    # the render with silk, kicad-cli's as the process asks, and the order notes from the
    # board's facts: written by hand on every run (svf run 3, row 37)
    from .kicad_render import render
    png, why = render(a.file, Path(out) / f"{design}_render.png", "top")
    print(f"  {png}: KiCad's render of the top, silk on" if png else f"  no render: {why}")
    notes = Path(out) / f"{design}_order-notes.txt"
    notes.write_text(fab.order_notes(a.file, rep, design, short, unsigned, unclean), encoding="utf-8")
    print(f"  {notes}: layers, size, finish, the through-hole parts, what is off, the stock")
    if unclean:
        print(f"NOT CLEAN, not for upload as it stands: {'; '.join(unclean)}")
        return 1
    print(f"next: upload {rep['zip'].name}, then {rep['bom'].name} and {rep['cpl'].name} at JLC's assembly step; "
          f"set the options from {notes.name}")
    return 0


def _silk(a) -> int:
    """The named reference labels (or every one) placed beside their parts
    (labels.py), each unplaced one reported and marked; then the name re-seated."""
    from . import labels, silk
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("silk is for a KiCad board")
    if a.side != "top" and not a.pins:
        raise SystemExit("silk --side bottom goes with --pins: the labels and the name are front silk")
    if a.redraw:
        if a.refs or a.all or a.name is not None or a.reface or a.pins or a.retext or a.trim:
            raise SystemExit("silk --redraw runs alone: it redraws those parts' silk and fab from the library, nothing else")
        out = a.o or a.file
        kept = _keep(a.file, "silk") if out == a.file else a.file
        for ref, (off, on) in labels.redraw(a.file, out, a.redraw).items():
            print(f"  {ref}: {off} silk/fab drawing(s) off, the library's {on} on; pads, texts, courtyard and model as placed")
        print(out)
        print(f"  what changed: pcb diff {kept} {out}")
        return 0
    if a.trim:
        if a.all or a.refs or a.name is not None or a.reface or a.pins or a.retext or a.at or a.crowded:
            raise SystemExit("silk --trim runs alone: it cuts outline silk off pads, for a part that cannot move")
        out = a.o or a.file
        kept = _keep(a.file, "silk") if out == a.file else a.file
        _silk_trim(a.file, out)
        print(out)
        print(f"  what changed: pcb diff {kept} {out}" if out == a.file else f"  the board as it was: {a.file}")
        return 0
    if a.retext:
        if a.refs or a.all or a.name is not None or a.reface or a.pins:
            raise SystemExit("silk --retext runs alone: it changes one text's words, nothing moves")
        out = a.o or a.file
        if out == a.file:
            _keep(a.file, "silk")
        old, new = a.retext
        hit = labels.retext(a.file, out, old, new)
        print(f"  {len(hit)} text(s) {old!r} " + (f"now {new!r}" if new else "taken off") + f" on {', '.join(sorted(set(hit)))}; spot, size and face kept")
        print(out)
        return 0
    if a.pins:
        if a.refs or a.all or a.name is not None or a.reface:
            raise SystemExit("silk --pins runs alone; then `pcb silk BOARD --all` places the labels round the names, then the name")
        return _silk_pins(a)
    if a.reface:
        if a.refs or a.all or a.name is not None:
            raise SystemExit("silk --reface runs alone: it moves nothing, only sets every silk text but the labels in the face")
        out = a.o or a.file
        if out == a.file:
            _keep(a.file, "silk")
        n = labels.reface(a.file, out, a.font)
        print(f"  {n} silk text(s) set in {a.font}, each at its own size and spot; reference labels untouched (they are --all's)")
        print(out)
        return 0
    if a.at:
        if a.refs or a.all or a.name is not None or a.reface or a.crowded:
            raise SystemExit("silk --at runs alone: one label to the spot named, nothing else moves")
        ref, *rest = a.at
        try:
            x, y, ang = float(rest[0]), float(rest[1]), (float(rest[2]) if len(rest) > 2 else 0.0)
        except (IndexError, ValueError):
            raise SystemExit("silk --at REF X Y [DEG]: mm in pcb's frame (KiCad's Y negated), degrees CCW")
        out = a.o or a.file
        if out == a.file:
            _keep(a.file, "silk")
        size = a.min_size if a.min_size is not None else labels.SIZE
        hit = labels.put_at(a.file, out, ref, x, y, ang, size, a.font)
        print(f"  {ref} label at ({x:g}, {y:g}) turned {ang:g}, {size:g} mm {a.font}: " + (f"touches {hit}" if hit else "clear"))
        print(out)
        print(f"next: pcb render {out} to see it" + (f"; or another spot: pcb silk {out} --at {ref} X Y DEG" if hit else ""))
        return 0
    if a.name is not None and not a.refs and not a.all:
        return _silk_name(a)
    if a.crowded:
        crowd = labels.crowded(a.file, a.font)
        print(f"  {len(crowd)} label(s) not clear where they stand" + (": " + ", ".join(f"{r} ({w})" for r, w in sorted(crowd.items())) if crowd else ""))
        a.refs = list(dict.fromkeys(list(a.refs or []) + sorted(crowd)))
        if not a.refs:
            print("  nothing to move")
            return 0
    if not a.refs and not a.all:
        raise SystemExit(f"refused: silk moves labels. Name the ones to move, or every one:\n"
                         f"  pcb silk {a.file} R3 C8    those labels, the rest untouched\n"
                         f"  pcb silk {a.file} --all    every label, then the name (pin names are --pins, their own step)")
    out = a.o or a.file
    if out == a.file:
        _keep(a.file, "silk")
    src = a.file
    if a.all:
        # says it, cuts nothing: an outline on a pad is a part to move, and --trim is its own step (12/14)
        _silk_on_pads(a.file)
    passes = [(labels.SIZE, labels.GAPMAX, False)]
    if a.min_size is not None:
        if not 0.5 <= a.min_size < labels.SIZE:
            raise SystemExit(f"refused: --min-size is between 0.5 and {labels.SIZE} mm")
        sz = labels.SIZE
        while sz - 0.1 > a.min_size + 1e-6:
            sz = round(sz - 0.1, 3) if sz != labels.SIZE else 0.9
            passes.append((sz, labels.GAPMAX, False))
        if passes[-1][0] != a.min_size:
            passes.append((a.min_size, labels.GAPMAX, False))
        passes += [(a.min_size, labels.GAPMAX, True), (a.min_size, 3.0, True)]
    want = None if a.all else a.refs
    placed, sizes = {}, {}
    for i, (sz, gmax, rows) in enumerate(passes):
        rep_i = labels.place(src, out, want, a.font, keep_hidden=a.keep_hidden, size=sz, gapmax=gmax, rows=rows)
        if i == 0:
            rep = rep_i
        else:
            rep["moved"] += rep_i["moved"]
            rep["unplaced"] = rep_i["unplaced"]
            rep["old_notes"] += rep_i["old_notes"]
        for r, c in rep_i["placed"].items():
            placed[r] = c
            sizes[r] = (sz, gmax, rows)
        src = out
        want = sorted(rep_i["unplaced"])
        if not want:
            break
    rep["placed"] = placed
    unplaced = rep["unplaced"]
    if len(passes) > 1:
        for v0 in passes:
            got = sorted(r for r, v in sizes.items() if v == v0)
            sz, gmax, rows = v0
            if got and v0 != passes[0]:
                print(f"  at {sz:g} mm" + (" in the gap beside it, its row's side" if rows else "")
                      + (f", up to {gmax:g} mm off its part" if gmax != labels.GAPMAX else "") + f": {' '.join(got)}")
    if unplaced and a.min_size is None:
        # a label its part's sides cannot hold goes to the nearest clear spot within reach, off pads and
        # other silk, rather than staying on copper or under a neighbour; still circled when none
        from . import silk as _silk
        notes: dict = {}
        rescued, _stuck = _silk.seat_labels(out, out, reach=8.0, rescue=set(unplaced), notes=notes)
        if rescued:
            _silk.clear_markers(out, out, [r for r, _x, _y in rescued])
            for r, x, y in rescued:
                # the pass also moves a placed label it finds on a pin name (F1 on thermo); one line a label (svf run 4, row 26)
                why = unplaced.pop(r, None)
                print(f"  {r}: " + (f"no spot beside its part ({why})" if why else "its spot beside its part touched a pin name")
                      + (f"; {notes[r]}; there, at ({x:.1f}, {y:.1f})" if r in notes else f"; moved to the nearest clear spot at ({x:.1f}, {y:.1f})"))
    sides = {}
    for c in placed.values():
        sides[c["side"]] = sides.get(c["side"], 0) + 1
    turned = sum(1 for c in placed.values() if c["ang"])
    print(f"  {len(placed)} of {rep['total']} label(s) placed, {labels.SIZE:g} mm (40 mil) {a.font}: "
          + ", ".join(f"{n} {k}" for k, n in sorted(sides.items(), key=lambda kv: -kv[1]))
          + (f"; {turned} turned 90" if turned else ""))
    for ref, why in sorted(unplaced.items()):
        print(f"  unplaced {ref}: {why}")
    if rep["moved"]:
        print(f"  moved to its next-best spot to make room: {' '.join(rep['moved'])}")
    if rep["guessed"]:
        print(f"  no courtyard, its pads and outline taken as one: {' '.join(rep['guessed'])}")
    if rep["unhidden"]:
        print(f"  hidden labels made visible: {' '.join(rep['unhidden'])}")
    if rep["offsilk"]:
        print(f"  no label on silk, left alone: {' '.join(rep['offsilk'])}")
    if rep["old_notes"]:
        print(f"  {len(rep['old_notes'])} earlier label note(s) off User.Comments: " + "; ".join(repr(t) for t in rep["old_notes"]))
    if unplaced:
        print(f"  each unplaced label left where it was, shown, and circled on User.Comments with its reasons; a rerun tries it again")
    print(out)
    if a.name is None:
        a.name = silk.current_name(out)          # a name already on the board moves off the new labels (U1 landed on MCP23017)
    if a.name is not None:
        a.file = out
        _silk_name(a)
    if unplaced:
        smaller = "" if a.min_size is not None else f"pcb silk {out} {' '.join(sorted(unplaced))} --min-size 0.8 (smaller, up to 3 mm off its part), or "
        print(f"next: {smaller}make room by the parts named and rerun with those refs; "
              f"before the route the placement look waits for these (the part or its neighbour moves); after it the board goes on to pcb fab either way")
    return 0


def _silk_trim(src: Path, out: Path) -> dict:
    """silktrim.run from src into out, one line a part trimmed; the report."""
    from . import silktrim
    rep = silktrim.run(src, out)
    n = silktrim.total(rep)
    if not n:
        print("  outline silk: none on a pad, nothing trimmed")
        return rep
    for line in silktrim.lines(rep, True):
        print(line)
    print(f"  outline silk: {n} shape(s) on {len(rep)} part(s) cut back {silktrim.CLEAR:g} mm off the pads' mask openings, "
          f"on this board only; no part moved")
    return rep


def _seat_labels(out: Path) -> bool:
    """Labels on a pin name moved off it (silk.seat_labels), printed; False when one found no spot."""
    from . import silk
    moved, stuck = silk.seat_labels(out, out)
    if moved:
        print(f"  {len(moved)} label(s) moved off the pin names: " + " ".join(f"{r}({x:.1f}, {y:.1f})" for r, x, y in moved))
    if stuck:
        print(f"left: label(s) {' '.join(stuck)} sit on a pin name with no clear spot within 6 mm; the pin names stay. "
              f"Move the parts round them and rerun: before the route the placement look waits for these; after it the board goes on to pcb fab either way")
        return False
    return True


def _pin_names(a, src: Path, out: Path, refs) -> bool:
    """silk.place_pins on src into out, printed per header; False, with the
    blocked pins, the band each header needs and a next: line, when a pin has no spot."""
    import re
    from . import silk
    reps, replaced = silk.place_pins(src, out, refs, face=a.font, side=a.side)
    n = blocked = 0
    fixes = []
    back = set() if a.side == "bottom" else _names_can_go_back(src)
    for r in reps:
        n += len(r["placed"])
        names = " ".join(f"{num}={t}" + (f"({full})" if full else "") for num, t, full in r["placed"])
        print(f"  {r['ref']}, {'a column, upright' if r['axis'] == 'v' else 'a row, turned 90'}, "
              f"{r['where']} of the pins: {names or 'nothing placed'}")
        for num, name, why in r["blocked"]:
            print(f"    blocked {r['ref']} pin {num} {name}: {', '.join(why[:4])}")
        for num, why in r["blank"]:
            print(f"    blank {r['ref']} pin {num}: {why}")
        if r["blocked"]:
            blocked += len(r["blocked"])
            print(f"    {r['ref']} needs a {r['band']:.1f} mm band on its {r['where']} (the widest name at {silk.PIN_SIZE:.1f} mm and a 0.3 mm gap)")
            parts = sorted({m.group(1) for _n, _nm, why in r["blocked"] for w in why
                            if (m := re.match(r"^([A-Z]+\d+)\b", w)) and m.group(1) != r["ref"]})
            edge = any("the board edge" in why for _n, _nm, why in r["blocked"])
            vias = any(w == "via" for _n, _nm, why in r["blocked"] for w in why)
            fix = []
            if r["ref"] in back and parts and not edge:
                # what `pcb where` offered these parts the band for (7c82ac11): the names to the back
                fixes.append(f"{r['ref']}'s pins are through-hole and nothing stands on the back under its band, so its names "
                             f"print there: pcb silk {out} --pins {r['ref']} --clear, then pcb silk {out} --pins {r['ref']} --side bottom")
                continue
            if parts or vias:
                fix.append(f"move {' '.join(parts + (['the via(s)'] if vias else []))} out of {r['ref']}'s {r['where']} band")
            if edge or r["widen"] > 0:
                fix.append(f"widen the outline {max(r['widen'], 0.1):.1f} mm on the {r['where']}")
            fixes.append(" and ".join(fix) if fix else f"clear {r['ref']}'s {r['where']} band")
    total = n + blocked
    print(f"  {n} of {total} pin name(s) on {'B.SilkS, mirrored' if a.side == 'bottom' else 'F.SilkS'}, {a.font or 'stroke font'} {silk.PIN_SIZE:.1f} mm"
          + (f"; {replaced} earlier one(s) replaced" if replaced else ""))
    if blocked:
        print(f"unplaced: {blocked} pin(s) have no clear spot; the rest are written. {'; '.join(fixes)}"
              f"{'' if all(' --side bottom' in f for f in fixes) else ', then rerun'}; before the route, make the band; after it the board goes on to pcb fab "
              f"either way")
        return False
    return True


def _names_can_go_back(board: Path) -> set[str]:
    """The connectors whose pin names can print on the back: through-hole pins and the back clear under
    the band (where.movable_bands, the test `pcb where` uses to offer a small part the band)."""
    from lcsc2kicad import sx
    from . import kicad
    from .where import movable_bands
    b = kicad.load(board)
    bands = _bands_for(board, b, sx.parse(board.read_text(encoding="utf-8"))[0], force=True)
    return {bd.ref for bd in movable_bands(b, bands)}


def _silk_pins(a) -> int:
    """Each header pin's net name beside its pad (silk.py); a label on one moves off, the name re-seats."""
    from . import silk
    out = a.o or a.file
    if out == a.file:
        _keep(a.file, "silk")
    every = [r.lower() for r in a.pins] == ["all"]
    if a.clear:
        if every:
            raise SystemExit("silk --pins REF ... --clear names the headers to clear")
        _, gone = silk.place_pins(a.file, out, a.pins, clear=True, side=a.side)
        print(f"  {gone} pin name(s) off {', '.join(a.pins)} on the {a.side}; nothing written in their place")
        print(out)
        return 0
    named = _pin_names(a, a.file, out, None if every else a.pins)
    if a.side == "bottom":                     # the labels and the name are front silk: nothing of theirs to move
        print(out)
        return 0
    if not _seat_labels(out) or not named:      # the names that fit are written; what is left is a hand nudge, never a failed step
        print(out)
        return 0
    print(out)
    name = silk.current_name(out)
    undo = (f"undo: cp {_states(a.file) / (a.file.stem + '.before-silk' + a.file.suffix)} {a.file}" if out == a.file else f"undo: rm {out}")
    if name is not None:                       # the name moves round the pin names too
        a.file, a.name = out, name
        _silk_name(a)
    print(undo)
    return 0


def _silk_name(a) -> int:
    """The board's name on the front silk (silk.py); no label moves."""
    from . import silk
    text = a.name.strip() or silk.default_name(a.file)
    out = a.o or a.file
    if out == a.file:
        _keep(a.file, "silk")
    size = a.size or silk.current_name_size(a.file) or NAME_SIZE      # a re-seated name keeps its size
    r = silk.place(a.file, out, text, size=size, thickness=a.thickness, face=a.font)
    rw, rh = r["room"]
    print(f"  {text!r} on F.SilkS at ({r['x']:.2f}, {r['y']:.2f}), {r['w']:.1f} x {r['h']:.1f} mm, {a.font or 'stroke font'} {r['size']:g} mm"
          + (f" (down from {size:g}: no room)" if r['size'] != size else "") + (", turned 90" if r['rot'] else "") + "; "
          f"clear room {rw:.1f} x {rh:.1f} mm around it" + (", the earlier name replaced" if r["replaced"] else ""))
    print(out)
    return 0


def _pour(a) -> int:
    """One named pour refit to the board outline; nothing else touched."""
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("pour is for a KiCad board")
    if a.pads and not a.spokes:
        raise SystemExit("pour --pads goes with --spokes --spoke-width W: those pads' own spoke width")
    if sum(map(bool, (a.fit, a.add, a.spokes, a.keepout, a.remove, a.priority, a.min_width is not None))) != 1:
        raise SystemExit("pour wants one of --fit NAME (that pour redrawn as the outline's rectangle), --add NET LAYER --rect X,Y,W,H (a new pour), "
                         "--spokes (every pour's pads joined by spokes), --keepout REF ... (no pour around those parts), --remove NET (its pours off), "
                         "--priority NAME N (that pour's fill priority), --min-width MM (narrow pours raised)")
    out = a.o or a.file
    if a.priority:
        try:
            n = int(a.priority[1])
        except ValueError:
            raise SystemExit(f"pour --priority NAME N: N a whole number, not {a.priority[1]!r}")
        if out == a.file:
            _keep(a.file, "pour")
        rep = kicad.pour_priority(a.file, out, a.priority[0], n)
        print(f"  {a.priority[0]}: priority {n} on {rep['set']} pour(s); {rep['fills_dropped']} fill(s) on {', '.join(rep['layers'])} dropped for KiCad to refill")
        for lab, net, pri in rep["table"]:
            print(f"    {pri:3d}  {lab}" + (f" ({net})" if net and net not in lab else ""))
        print(out)
        return 0
    if a.remove:
        if out == a.file:
            _keep(a.file, "pour")
        rep = kicad.pour_remove(a.file, out, a.remove)
        print(f"  {rep['removed']} {a.remove} pour(s) off {', '.join(rep['layers'])}; tracks, vias and keepouts untouched")
        print(out)
        if out == a.file:
            print(f"undo: pcb back {a.file} before-pour")
        return 0
    if a.min_width is not None:
        if out == a.file:
            _keep(a.file, "pour")
        raised = kicad.pour_min_width(a.file, out, a.min_width)
        for name, layer, old in raised:
            print(f"  {name} on {layer}: minimum width {U.mil(old)} -> {U.mil(a.min_width)}")
        print(f"  {len(raised)} pour(s) raised; unfilled, KiCad fills them" if raised else f"  every pour already at {U.mil(a.min_width)} or wider; nothing written")
        print(out)
        if raised:
            print(f"next: pcb drc {out}")
            if out == a.file:
                print(f"undo: pcb back {a.file} before-pour")
        return 0
    if a.keepout:
        if out == a.file:
            _keep(a.file, "pour")
        for r in kicad.pour_keepout(a.file, out, a.keepout, margin=a.margin, radius=a.radius):
            print(f"  {r['name']}: no pour within {r['radius']:g} mm of {r['ref']}'s origin on {', '.join(r['layers'])}; tracks and vias allowed")
        print(out)
        print(f"next: pcb drc {out}")
        return 0
    if a.spokes:
        if out == a.file:
            _keep(a.file, "pour")
        w = a.spoke_width if a.spoke_width else kicad.SPOKE_WIDTH
        if a.pads:
            done = kicad.pad_spokes(a.file, out, a.pads, w)
            print(f"  {len(done)} pad(s) on their own {U.mil(w)} spokes: {' '.join(done)}; fills dropped, KiCad refills them")
        if a.nets or not a.pads:
            rep = kicad.pour_spokes(out if a.pads else a.file, out, width=w, nets=a.nets)
            for name, layer, mode in rep["was_solid"]:
                print(f"  {name} on {layer}: {'solid' if mode == 'yes' else mode} -> spokes")
            print(f"  {rep['pours']} pour(s) join pads by spokes, {U.mil(rep['gap'])} gap, {U.mil(rep['width'])} wide"
                  + (f" ({', '.join(a.nets)} only)" if a.nets else "") + "; unfilled, KiCad fills them")
            if rep["crossed"]:
                print(f"  {rep['crossed']} round pad(s) set to a cross (KiCad's default on a round pad is an X)")
            if rep["dru_rule"]:
                print(f"  {out.with_suffix('.kicad_dru').name}: a clearance rule under {U.mil(0.2)} would have pulled the fills in; "
                      f"added the rule \"pours 0.2 mm to other nets\" ({U.mil(0.2)})")
        print(out)
        print(f"next: pcb drc {out}")
        return 0
    if a.add:
        try:
            rect = tuple(float(v) for v in a.rect.split(",")) if a.rect else None
        except ValueError:
            rect = ()
        if rect is not None and len(rect) != 4:
            raise SystemExit("pour --add wants --rect X,Y,W,H: mm, board frame like look's window, (X, Y) the bottom-left corner; no --rect covers the outline")
        if out == a.file:
            _keep(a.file, "pour")
        rep = kicad.pour_add(a.file, out, a.add[0], a.add[1], rect, clearance=a.clearance)
        x0, y0, x1, y1 = rep["rect"]
        print(f"  {rep['name']}: {rep['net']} on {rep['layer']}, {x1 - x0:g} x {y1 - y0:g} mm, priority {rep['priority']}"
              + (f", above the {rep['over']} pour(s) already there" if rep["over"] else "") + "; unfilled, KiCad fills it")
        if rep["island"]:
            n, l = rep["net"], rep["layer"]
            print(f"  island: no other {n} pour on {l} touches this one; the pads it serves join {n} only through a via whose copper reaches {n} elsewhere. "
                  f"Extend it to the main {n} region, or route those pads.")
        print(out)
        if out != a.file:
            print(f"next: the other pours (ground's and each rail's), then pcb astar {out}: the near runs, a via to its pour beside every pad, the route")
        return 0
    if out == a.file:
        _keep(a.file, "pour")
    rep = kicad.pour_fit(a.file, out, a.fit)
    fmt = lambda pts: " ".join(f"({x:g},{y:g})" for x, y in pts)
    print(f"  {rep['name']}: {fmt(rep['was'])} -> {fmt(rep['now'])}; {rep['fills_dropped']} stale fill(s) dropped for KiCad to refill")
    print(out)
    return 0


def _layers(a) -> int:
    """pcb layers BOARD 4 [--stackup jlc-4layer] -- a 2-layer KiCad board
    made 4-layer in place, with KiCad's own model: KiCad adds In1.Cu and
    In2.Cu to the layers table, every track, via, pad, zone and footprint
    stays where it was, and a through-hole pad not on every copper layer
    is put on all of them (a *.Cu pad already is; a through via spans them
    by definition). The stackup comes from the template's "stackup" block,
    JLC04161H-7628 by default: 1 oz outer, 0.5 oz inner, 7628 prepreg,
    1.6 mm. KiCad reads the board back to check the count, the thickness
    and every through pad and via on all four layers.

    Inner layers are In1.Cu and In2.Cu to pour and look, in1 and in2 to
    look --layer and near --layer. Back to 2 layers is
    `pcb back BOARD before-layers`, not this verb. The board's own count
    with a template's stackup rewrites the stackup alone: `pcb layers
    BOARD 2 --stackup jlc-2layer-2oz` for 2 oz copper."""
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("layers is for a KiCad board")
    b = kicad.load(a.file)
    if a.count not in (4, len(b.through())):
        raise SystemExit(f"layers {a.count}: 4 is the count this verb makes, or the board's own count to rewrite its stackup alone; a 4-layer board goes back with pcb back {a.file} before-layers")
    t = kicad.rules_template(a.stackup)
    t.setdefault("name", Path(a.stackup).stem)
    if len(b.through()) > a.count:
        raise SystemExit(f"layers {a.count}: {a.file.name} has {len(b.through())} copper layers already; fewer is pcb back {a.file} before-layers")
    out = a.o or a.file
    if out == a.file:
        _keep(a.file, "layers")
    rep = kicad.set_layers(a.file, out, a.count, t)
    ck, st = rep["check"], rep["stackup"]
    names = sorted(ck["names"], key=lambda n: (n != "F.Cu", n == "B.Cu", n))
    print(f"  copper: {rep['was']} -> {ck['copper']} layers, {', '.join(names)}" + ("" if rep["was"] != ck["copper"] else " (already; stackup rewritten)"))
    print(f"  stackup {st['name']}, {ck['thickness']:g} mm: " + " / ".join(
        f"{l['name'].replace('dielectric', 'd')} {l['thickness']:g}" + (f" {l['material']} Er {l['epsilon_r']:g}" if "material" in l else "")
        for l in st["layers"] if l["type"] not in ("Top Silk Screen", "Top Solder Paste", "Bottom Solder Paste", "Bottom Silk Screen")))
    print(f"  through pads: {rep['through']}, " + (f"{len(rep['fixed'])} put on every copper layer: {' '.join(rep['fixed'][:12])}" if rep["fixed"] else "all already on every copper layer")
          + f"; vias: {rep['vias']}, through")
    if ck["short_pads"] or ck["short_vias"]:
        print(f"  NOT ON EVERY LAYER after the change: pads {' '.join(ck['short_pads'][:12]) or 'none'}, vias {ck['short_vias']}")
    if rep["blind"]:
        print(f"  {len(rep['blind'])} blind or buried via(s) left as they are")
    print(out)
    return 0


def _where(a) -> int:
    """Every clear spot a part fits, ranked, or the nearest clear spots for a
    via; the answer as put or drag lines, and a map tile. Writes nothing to
    the board; a part's best spot is held for it (_where_held)."""
    from lcsc2kicad import sx
    from . import kicad, where as W
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("where is for a KiCad board")
    b = kicad.load(a.file)
    r = kicad.rules(a.file)
    doc = sx.parse(a.file.read_text(encoding="utf-8"))[0]
    ctx = W.context(doc, b)
    if ctx.bands and not _prints_pin_names(a.file)[0] and not a.bands:
        print("  " + _prints_pin_names(a.file)[1])
        ctx.bands = []
    if a.what[0].lower() != "via":
        held, key = _where_held(a.file)
        rc = 0
        for ref in a.what:
            rc = max(rc, _where_part(a, b, r, ctx, ref, held))
        _where_held(a.file, (held, key))
        return rc
    return _where_part(a, b, r, ctx, None, {})


def _where_held(board: Path, save: tuple | None = None):
    """The spots `where` has offered on this board, ref -> [x0, y0, x1, y1, layer],
    kept in build/pcb/where-held.json while the board file is unchanged: the second
    of two `where`s near one pin offered the first one's spot again (C8, R15; svf
    run 5, row 20). With save, writes them back."""
    import hashlib, json
    f = _work(board) / "where-held.json"
    if save is not None:
        held, key = save
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"board": key, "held": held}, indent=1) + "\n")
        return None
    key = hashlib.sha1(board.read_bytes()).hexdigest()
    try:
        d = json.loads(f.read_text())
        return (d.get("held", {}) if d.get("board") == key else {}), key
    except (OSError, ValueError):
        return {}, key


def _where_accept(file: Path, b, r, ref: str, near: str | None):
    """where's refusal of a spot, asked best first (where.spots' accept): the spot put would refuse,
    by put's own test (put_lands_on: extents, pads, silk and courtyard, a pair that overlapped before
    or a part still at the seed's spot not held against it), and, with --near, the spot the near
    gate's run from the part's pad on that net cannot lay from, by easy.fit as tuck's near pass
    calls it. Summer and ch32: `best:` refused by put; C2's best under U3 failed the gate."""
    import copy
    from . import easy as E, kicad, route
    from .route import extent
    from .tuck import _place, is_ground
    part = b.component(ref)
    before = _overlap_pairs(b)
    fresh = _unplaced(file, b)
    # what a spot may not land on: a part of its own side, and the through-hole pins of a part on the other
    # (a back-side part stands under a front-side jack or pot, clear of its pins)
    from .against import pad_box
    others = []
    for c in b.components:
        if c.ref == ref or c.ref in fresh or tuple(sorted((c.ref, ref))) in before:
            continue
        if c.side == part.side:
            others.append((c.ref, extent(c)))
        else:
            others += [(c.ref, pad_box(p)) for p in c.pads if p.side == "Both"]
    lay = 1 if part.side == "Bottom" else 0
    run = None
    if near:
        nref, _, num = near.partition(".")
        nc = b.component(nref)
        q = next((p for p in (nc.pads if nc else []) if p.number == num), None)
        mine = [k for k, p in enumerate(part.pads) if q is not None and p.net == q.net and p.net >= 0]
        # ground is the pour's and the vias' (placement only); a fine-pitch pin's run starts from
        # pcb fanout's stub, laid first (tuck's easy_ok, the same two exemptions)
        fanned = nc is not None and not re.match(r"(J|CN|P|X|CON|USB)\d", nc.ref) and fine_pitch(nc) is not None
        if mine and not is_ground(b.nets.get(q.net, "")) and not fanned and (q.side == "Both" or (q.side == "Bottom") == (lay == 1)):
            wd = kicad.NetClasses(file).width(b.nets.get(q.net, ""))
            g = copy.copy(b)
            g.components = [c for c in b.components if c.ref != ref]
            cl = route.Claims(g, type(r)(wd, r.clearance, r.notes))
            pads_ = [(c.ref, p) for c in g.components for p in c.pads if p.side == "Both" or (p.side == "Bottom") == (lay == 1)]
            run = (q, mine, wd, cl, pads_, _dru_clearances(file))

    def accept(s):
        x0, y0, x1, y1 = s.box
        for o, B_ in others:
            if x0 < B_[2] - 0.05 and B_[0] < x1 - 0.05 and y0 < B_[3] - 0.05 and B_[1] < y1 - 0.05:
                d = min(min(x1, B_[2]) - max(x0, B_[0]), min(y1, B_[3]) - max(y0, B_[1]))
                return "put would refuse them", f"{s.command(ref)}: {ref} on {o} ({d:.1f} mm)"
        if run is not None:
            q, mine, wd, cl, pads_, pad_rule = run
            at = _place(part, s.x, s.y, s.angle)
            why = ""
            for k in mine:
                k_ = at.pads[k]
                path, how = E.fit(cl, pads_ + [(ref, p) for p in at.pads], k_, f"{ref}.{k_.number}", q, near, lay, wd, r.clearance, pad_rule)
                if path is not None:
                    return None
                why = why or f"{s.command(ref)}: run {ref}.{k_.number} -> {near} would not lay ({how})"
            return "the near gate would not lay the run", why
        return None
    return accept


def _where_part(a, b, r, ctx, ref, held: dict) -> int:
    """One `where`: a part's spots (ref) ranked, or a via's (ref None); prints and draws its tile.
    A part's best spot joins held; the spots held for other parts are refused."""
    from . import where as W
    board = str(a.file)
    marks, lines = [], []
    if ref is None:
        if len(a.what) != 3:
            raise SystemExit("where via X Y: the via's centre in the board frame, KiCad's Y negated")
        x, y = float(a.what[1]), float(a.what[2])
        v, found, here = W.via_spots(b, r, ctx, x, y, radius=a.radius if a.radius_given else 5.0, top=a.top)
        lines.append(f"where via {v.net or '(no net)'} at ({v.x:g}, {v.y:g}), {U.mil(2 * v.r)}: {v.tracks} track end(s) on it"
                     + ("; a drag stretches them" if v.tracks else "") + (", a pour stitching via" if v.stitch else "")
                     + ("; clear where it is, the nearest other spots below" if here else "; not clear where it is"))
        if not found:
            lines.append("  nothing clear within reach; widen --radius")
        for k, (px, py, d) in enumerate(found, 1):
            lines.append(f"  {k:>2}  ({px:g}, {py:g})  {d:.2f} mm")
            marks.append(("circle", (px, py, v.r), f"#{k}"))
        marks.append(("circle", (v.x, v.y, v.r), "now"))
        if found:
            px, py, _ = found[0]
            lines.append(f'best: pcb put {board} "drag {v.x:g} {v.y:g} {px - v.x:+.2f} {py - v.y:+.2f}"')
        clip = (v.x - 6, v.y - 6, v.x + 6, v.y + 6)
        name = f"where-via-{v.x:g}_{v.y:g}"
    else:
        at = tuple(a.at) if a.at else None
        others = {k: v for k, v in held.items() if k != ref}
        ranked, fitting, (ox, oy), near_net, refused = W.spots(b, r, ctx, ref, near=a.near, at=at, radius=a.radius, step=a.step, held=others,
                                                               edge=not _placeholder(a.file, b), accept=_where_accept(a.file, b, r, ref, a.near))
        part = b.component(ref)
        nets = sorted({b.nets.get(p.net, "") for p in part.pads if p.net >= 0} - {""})
        poured = [n for n in nets if n in ctx.pour]
        origin = f"near {a.near}" if a.near else (f"at ({ox:g}, {oy:g})" if at else f"around ({ox:.2f}, {oy:.2f}), the centre of the pads it connects to")
        lines.append(f"where {ref} ({', '.join(n for n in nets if n not in poured) or 'no signal nets'}"
                     + (f"; {', '.join(poured)} poured" if poured else "") + f") {origin}: "
                     + f"{fitting} spot(s) fit within {a.radius:g} mm at 0/90/180/270, {len(ranked)} after folding")
        if refused.get("island"):
            # summer: `where C1 --near U1.8` on a block staged alone, "20101 spot(s) leave the outline"
            lines.append("  staged block, off the outline: searched with no board edge (the edge is a wall only round an origin on the board)")
        for kind, (n_, why) in refused.get("accept", {}).items():
            lines.append(f"  {n_} better-ranked spot(s) left out: {kind} (first: {why})")
        if refused.get("held"):
            lines.append(f"  {refused['held']} spot(s) held for {', '.join(sorted(others))}, offered by an earlier where on this board as it stands")
        if not ranked:
            lines.append(f"  nothing fits: {refused['outline']} spot(s) leave the outline, {refused['body']} land on another part, {refused['copper']} put a pad on copper; "
                         f"in the way of the nearest: {', '.join(refused['in_the_way']) or 'nothing named'}")
            lines.append(f"  widen --radius, or move what is in the way (pcb look {board} {ox - a.radius:g},{-(oy + a.radius):g},{2 * a.radius:g},{2 * a.radius:g})")
        else:
            nearcol = f" {'near':>6}" if a.near else ""
            lines.append(f"  {'#':>2} {'angle':>5} {'x':>9} {'y':>9} {'ratline':>8} {'vias':>4} {'dist':>6}{nearcol}")
            for k, s in enumerate(ranked[:a.top], 1):
                lines.append(f"  {k:>2} {s.angle:>5} {s.x:>9g} {s.y:>9g} {s.ratline:>8.1f} {len(s.vias):>4} {s.dist:>6.1f}"
                             + (f" {s.near:>6.1f}" if a.near else "") + ("   <- now" if s.now else "")
                             + (f"   in {', '.join(s.band)}'s legend band" if s.band else ""))
                marks.append(("circle", (s.x, s.y, 0.6), f"#{k} {s.angle}"))
            now = next((s for s in ranked if s.now), None)
            if now and now not in ranked[:a.top]:
                lines.append(f"  now: rank {ranked.index(now) + 1}, ratline {now.ratline:.1f}")
            lines.append(f"ratline: mm of straight line from each of {ref}'s pads to the nearest pad of that net on another part, poured nets left out; "
                         f"vias: pour stitching vias under a pad, each with a drag after the best line; dist: mm from the origin; copper under the body is not in the way; "
                         f"tracks ending on {ref}'s own pads refuse no spot, a move carries them"
                         + ("; near: mm from that pin to the pad on its net" if a.near else "")
                         + f"; a spot within {W.FOLD:g} mm of a better one at the same angle is folded into it"
                         + (f"; a spot in a legend band ranks {W.BAND_COST:g} mm behind" if any(s.band for s in ranked[:a.top]) else ""))
            best = ranked[0]
            lines.append(f'best: pcb put {board} "{best.command(ref)}"')
            held[ref] = [*best.box, 1 if b.component(ref).side == "Bottom" else 0]
            for j in best.band:
                lines.append(f"  in {j}'s legend band: {j}'s pins are through-hole and the back is clear there, so its names print on B.SilkS: "
                             f"pcb silk {board} --pins {j} --side bottom")
            bx0, by0, bx1, by1 = best.box
            marks += [("line", (bx0, by0, bx1, by0), ""), ("line", (bx1, by0, bx1, by1), ""), ("line", (bx1, by1, bx0, by1), ""), ("line", (bx0, by1, bx0, by0), "")]
            for sv in best.vias:
                _v, f, _here = W.via_spots(b, r, ctx, sv.x, sv.y, keep_out=best.pads, top=1)
                if f:
                    lines.append(f'  then: pcb put {board} "drag {sv.x:g} {sv.y:g} {f[0][0] - sv.x:+.2f} {f[0][1] - sv.y:+.2f}"')
                else:
                    lines.append(f"  then: the via at ({sv.x:g}, {sv.y:g}) has no clear spot within 5 mm; pcb where {board} via {sv.x:g} {sv.y:g} --radius 10 looks further")
        clip = (ox - a.radius - 4, oy - a.radius - 4, ox + a.radius + 4, oy + a.radius + 4)
        name = f"where-{ref}"
    print("\n".join(lines))
    # a via's window is 12 mm: at a part's 20 px/mm it came out 240 px, the labels unreadable
    px = min(60.0 if name.startswith("where-via") else 20.0, 2000.0 / max(1e-6, clip[2] - clip[0]))
    tile = _work(a.file) / "tiles" / f"{name}.svg"
    tile.parent.mkdir(parents=True, exist_ok=True)
    tile.write_text(to_svg(b, clip, px, f"{a.file.name}  {name}  {px:g} px/mm", marks=marks))
    conv = _rsvg()
    if conv:
        subprocess.run([conv, str(tile), "-o", str(tile.with_suffix(".png"))], check=False)
        print(tile.with_suffix(".png"))
    return 0 if any(l.startswith("best:") for l in lines) else 1


def _set_widths(a) -> int:
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("widths --set is for a KiCad board")
    if a.set is None or not a.at:
        raise SystemExit("widths --set MIL --at X,Y [X,Y ...]: both, the width and at least one point")
    if a.set <= 0:
        raise SystemExit(f"widths --set {U.num(a.set)}: a width is more than 0 mil")
    pts = []
    for v in a.at:
        try:
            x, y = (float(t) for t in v.split(",")[:2])
        except ValueError:
            raise SystemExit(f"--at {v!r}: X,Y in mm, board frame (KiCad's Y negated)")
        pts.append((x, y))
    out = a.o or a.file
    if out == a.file:
        _keep(a.file, "widths")
    changed = kicad.set_widths(a.file, Path(out), a.set, pts)
    for c in changed:
        print(f"  {c['net'] or '(no net)'} {c['layer']} ({c['a'][0]:g}, {c['a'][1]:g})-({c['b'][0]:g}, {c['b'][1]:g}): {U.num(c['old'])} -> {U.mil(a.set)}, at {c['at'][0]:g},{c['at'][1]:g}")
    print(f"{out}: {len(changed)} segment(s) set to {U.mil(a.set)}")
    return 0


def _strip(a) -> int:
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("strip is for a KiCad board")
    _keep(a.file, "strip")
    nets = {n for n in (a.net or "").replace(",", " ").split() if n}
    at = tuple(float(v) for v in a.at.split(",")[:2]) if getattr(a, "at", None) else None
    keep_refs = set()
    if getattr(a, "keep", None):
        from sch.circuit import parse
        from sch.project import project
        blocks = dict(parse(project(a.file).circuit).blocks)
        for b in a.keep.split(","):
            if b not in blocks:
                raise SystemExit(f"no block {b}; the blocks are {' '.join(blocks)}")
            keep_refs |= set(blocks[b])
    if getattr(a, "pours", False) and (at is not None or keep_refs):
        raise SystemExit("--pours takes every pour (of --net); it does not combine with --at or --keep")
    layer = getattr(a, "layer", None)
    if getattr(a, "end", False) and at is None:
        raise SystemExit("--end narrows --at to the copper ending at the point; give the point with --at")
    if layer and at is None:
        raise SystemExit("--layer limits --at; with no point there is nothing for it to pick (--net takes a net on every layer)")
    cut: list = []
    locked = 0
    if nets and at is None:
        from lcsc2kicad import sx
        doc = sx.parse(a.file.read_text(encoding="utf-8"))[0]
        ids = {str(n[1]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2 and str(n[2]) in nets}
        locked = sum(1 for n in doc if isinstance(n, list) and n and n[0] == "segment" and sx.get(n, "locked") is not None
                     and sx.get(n, "net") is not None and (str(sx.get(n, "net")[1]) in nets or str(sx.get(n, "net")[1]) in ids))
    segs, vias, zones = kicad.strip(a.file, a.o or a.file, nets, at=at, keep_refs=keep_refs, only_zones=getattr(a, "pours", False),
                                    layer=layer, cut=cut, end=getattr(a, "end", False), bare=getattr(a, "stitch", False))
    for kind, net, lay, off, geo in cut:
        where = f" ({geo[0]:g}, {-geo[1]:g})-({geo[2]:g}, {-geo[3]:g})" if geo else ""
        print(f"  cut {'track' if kind == 'segment' else kind} [{net or 'no net'}] on {lay}{where}"
              + (f": nothing under the point, the nearest track {off:.2f} mm off it" if off else ""))
    if at is not None and not cut:
        print(f"  nothing at {a.at}: no track or via there or within a track width of it; pcb near {a.o or a.file} {a.at} says what is there")
    if at is not None and not nets and cut:
        print(f"  WARNING: --at with no --net cut every net under the point: {', '.join(sorted({c[1] or 'no net' for c in cut}))}; "
              "the .before-strip copy undoes it")
    if at is not None and cut and not getattr(a, "no_fence", False):
        fences = kicad.strip_fences(cut, kicad.rules(a.o or a.file).clearance + 0.2)
        if fences:
            kicad.keepouts_add(a.o or a.file, a.o or a.file, fences)
            print(f"  {len(fences)} fence(s) where the cut track ran (strip-fence, tracks only): a re-route with --keep-input-copper "
                  f"goes another way instead of laying it back; pcb keepout {a.o or a.file} --strip after the route")
    print(f"  {segs} track(s), {vias} via(s), {zones} pour(s) removed" + (f" on {' '.join(sorted(nets))}" if nets else "")
          + (f"; {a.keep}'s own routing kept" if keep_refs else "") + "; every part where it was")
    if locked:
        # the control board: +12V stripped whole lost its near runs, and the router drew the input run worse
        print(f"  {locked} of them locked: next: pcb wire {a.o or a.file} --near --easy "
              "lays them back before the router")
    if not nets and at is None and not keep_refs and not getattr(a, "pours", False):
        # the whole board unrouted: the routing's keepouts go with it
        gone = kicad.keepout_strip(a.o or a.file, a.o or a.file, routing=True)
        if gone:
            print(f"  {len(gone)} routing keepout(s) removed with the copper: {' '.join(sorted(set(gone)))}; "
                  "a keepout that forbids pads or footprints (an antenna's area) stays")
    print(a.o or a.file)
    return 0


def _ringless(text: str):
    """Each plated hole with no copper ring (pad size at or under its drill):
    (start, end, ref, size, drill) of the pad's s-expression in the board text."""
    import re
    out = []
    for m in re.finditer(r'\(pad "[^"]*" thru_hole ', text):
        depth, i = 0, m.start()
        while True:
            c = text[i]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        body = text[m.start():i + 1]
        size = re.search(r'\(size ([\d.]+) ([\d.]+)\)', body)
        drill = re.search(r'\(drill (?:oval )?([\d.]+)', body)
        if not size or not drill:
            continue
        w, h, d = float(size.group(1)), float(size.group(2)), float(drill.group(1))
        if max(w, h) <= d + 1e-6:
            fp = text.rfind('(footprint "', 0, m.start())
            ref = re.search(r'\(property "Reference" "([^"]*)"', text[fp:m.start()])
            out.append((m.start(), i + 1, (ref.group(1) if ref else "") or "(no ref)", max(w, h), d))
    return out


def _board_only_holes(text: str) -> tuple[str, int]:
    """A hole drawn as a footprint with no reference is board furniture:
    board_only keeps KiCad's schematic parity from calling it an extra
    footprint the sheet lacks (the turn-signal import's three)."""
    import re
    marked = 0
    for m in reversed(list(re.finditer(r'\(footprint "[^"]*"\s*\(layer "[^"]*"\)\s*\(uuid "[^"]*"\)\s*\(at [^)]*\)', text))):
        head = text[m.start():m.start() + 3000]
        body = head.split("(pad", 1)
        if ('(property "Reference" ""' in body[0] and len(body) > 1 and re.match(r'\s*"[^"]*"\s+np_thru_hole', body[1])
                and "(attr" not in body[0]):
            text = text[:m.end()] + "\n\t\t(attr board_only exclude_from_pos_files exclude_from_bom)" + text[m.end():]
            marked += 1
    return text, marked


def _block_copy(a) -> tuple[list[str], dict[str, str], dict[str, str], Path, str]:
    """(the copy's refs in block-line order, the design's LCSC id per ref,
    the library block's parts in file order, the block folder, its name)."""
    from sch.circuit import parse
    from sch.project import project
    from sch.card import LIBRARY
    block = a.block_dir.expanduser()
    if not block.is_dir() and "/" not in str(block) and (LIBRARY / block.name).is_dir():
        block = LIBRARY / block.name        # a bare name is a library block
    block = block.resolve()
    # found the way sch paste finds it: ldo-lp5907-3v3 keeps its files as ldo_lp5907_3v3
    blk = project(block)
    name, bcirc = blk.name, blk.circuit
    if not bcirc or not bcirc.is_file():
        raise SystemExit(f"{block} is not a block folder: no circuit file in docs/ (a bare name looks in {LIBRARY})")
    circ = project(a.file).circuit
    if not circ or not circ.is_file():
        raise SystemExit(f"{a.file} has no circuit file beside it ({circ}): stamp and harvest read the design's "
                         f"block lines from docs/NAME.txt, so run on the board in its design folder")
    st = parse(circ)
    lines = {n: list(refs) for n, refs in st.blocks}
    if a.block not in lines:
        raise SystemExit(f"{circ.name} has no block {a.block}; its blocks are {' '.join(lines)}")
    return lines[a.block], {p[0]: p[1] for p in st.parts}, {p[0]: p[1] for p in parse(bcirc).parts}, block, name


def _harvest(a) -> int:
    from . import blockboard as bb, kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("harvest reads a KiCad board")
    refs, lcsc, bparts, block, name = _block_copy(a)
    ref_map, notes = bb.pair(refs, lcsc, bparts)
    sheet = block / "kicad" / f"{name}.kicad_sch"
    nl = kicad.netlist(sheet)
    nets = {(pin[0], pin[1]): n for n, pins in nl.nets.items() for pin in pins}
    out = block / "kicad" / f"{name}.kicad_pcb"
    if out.exists():
        if not a.force:
            raise SystemExit(f"{out} exists; --force replaces it and keeps the old one in {block / 'build' / 'pcb'}")
        _keep(out, "harvest")
    notes += bb.harvest(a.file, refs, ref_map, nets, {c.ref: c.tstamp for c in nl.comps},
                        {c.ref: c.footprint for c in nl.comps}, sheet.name, out)
    for n in notes:
        print(f"  {n}")
    print(out)
    print(f"next: pcb stamp BOARD {block} --block NAME, on a design that pasted {name}")
    return 0


def _stamp(a) -> int:
    from . import blockboard as bb
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("stamp writes a KiCad board")
    if a.donor or a.to:
        # one placed block's copper onto its siblings on this board (blockboard.siblings)
        if not (a.donor and a.to):
            raise SystemExit("stamp BOARD --from BLOCK --to BLOCK ...: both, the donor and its siblings (pcb blocks BOARD lists them)")
        if a.block_dir or a.block or a.map:
            raise SystemExit("stamp --from/--to copies between blocks on BOARD: no block folder, --block or --map beside them")
        blocks = _blocks(a.file).get("blocks", {})
        _keep(a.file, "stamp")
        notes, chips = bb.siblings(a.file, blocks, a.donor, a.to, [n for n in (a.net or "").split(",") if n] or None)
        for n in notes:
            print(f"  {n}")
        print(a.file)
        print(f"next: pcb drc {a.file}; " + "; ".join(f"pcb look {a.file} {c} --layer top" for c in chips))
        print(f"undo: pcb back {a.file} before-stamp")
        return 0
    if a.block_dir is None:
        raise SystemExit("stamp needs a block folder with --block NAME, a donor board with --map, or --from BLOCK --to BLOCK ...")
    if a.map:
        # any routed board's parts onto these, paired by name (blockboard.stamp_board)
        donor = a.block_dir if a.block_dir.suffix.lower() == ".kicad_pcb" else None
        if donor is None or not donor.is_file():
            raise SystemExit("with --map, the second argument is the donor .kicad_pcb")
        try:
            ref_map = dict(w.split("=", 1) for w in a.map.split(",") if w)
        except ValueError:
            raise SystemExit("--map wants REF=DONOR pairs, comma separated: U1=U1,R2=R4")
        _keep(a.file, "stamp")
        for n in bb.stamp_board(a.file, donor, ref_map):
            print(f"  {n}")
        print(a.file)
        _outline_note(a.file, donor, ref_map)
        print(f"next: pcb drc {a.file}; pcb blocks {a.file} --group NAME {' '.join(ref_map)} to move them as one")
        print(f"undo: pcb back {a.file} before-stamp")
        return 0
    if not a.block:
        raise SystemExit("stamp needs --block NAME, or --map REF=DONOR,... with a donor board")
    refs, lcsc, bparts, block, name = _block_copy(a)
    source = block / "kicad" / f"{name}.kicad_pcb"
    from . import putlines
    from sch.project import project
    record = putlines.records(project(block).circuit)
    if record:
        return _stamp_lines(a, refs, lcsc, bparts, block, name, source, record)
    if not source.is_file():
        raise SystemExit(f"{name} has no board yet: `pcb harvest DONOR.kicad_pcb {block} --block NAME` makes one from a design that routed it")
    ref_map, notes = bb.pair(refs, lcsc, bparts)
    _keep(a.file, "stamp")
    notes += bb.stamp(a.file, ref_map, source)
    for n in notes:
        print(f"  {n}")
    print(a.file)
    _outline_note(a.file, source, ref_map)
    print(f"next: pcb drc {a.file}; pcb put {a.file} \"move {a.block} DX DY\" moves the block with its copper")
    print(f"undo: pcb back {a.file} before-stamp")
    return 0


def _outline_note(board: Path, donor: Path, ref_map: dict[str, str]) -> None:
    """A donor that brings its own board edge says so.
    DONOR.outline.json beside the donor board names a notch under one of its
    parts; stamp lays no edge, it prints the one command that cuts it on this board, in this board's refs."""
    import json
    side = donor.with_suffix(".outline.json")
    if not side.is_file():
        side = donor.parent / (donor.stem.split(".")[0] + ".outline.json")
    if not side.is_file():
        return
    n = (json.loads(side.read_text(encoding="utf-8")) or {}).get("notch")
    if not n:
        return
    mine = next((t for t, d in ref_map.items() if d == n["ref"]), None)
    side = ""
    behind = n.get("behind") or []                                  # one part, or several whose middle is behind (a pair either side)
    behind = [behind] if isinstance(behind, str) else list(behind)
    back = [t for t, d in ref_map.items() if d in behind]
    if mine and back:                                               # the notch opens away from what the json names as behind it
        from . import kicad
        import lcsc2kicad.sx as sx
        fps = kicad._fp_by_ref(sx.parse(board.read_text(encoding="utf-8"))[0])
        if mine in fps and all(t in fps for t in back):
            mx, my = kicad.fp_at(fps[mine], 2)
            pts = [kicad.fp_at(fps[t], 2) for t in back]
            bx, by = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
            dx, dy = mx - bx, my - by
            side = " --side " + (("bottom" if dy > 0 else "top") if abs(dy) >= abs(dx) else ("right" if dx > 0 else "left"))
    print("  OUTLINE: this block brings a cutout in the board's edge, and its parts are placed for it:")
    mouth = f", outside corners {n['mouth']:g} mm" if n.get("mouth") else ""
    print(f"  OUTLINE: a {n['width']:g} x {n['depth']:g} mm notch, inner corners {n.get('radius', 0.5):g} mm{mouth}, into the edge under "
          f"{mine or '(not mapped: ' + n['ref'] + ')'}. {n.get('why', '')}".rstrip())
    if mine:
        past = n.get("origin_in", n["depth"])                         # how far in from the edge the part's origin stands on the block's own board
        print(f"next: FIRST, the cutout: pcb outline --notch {mine} {n['width']:g} {n['depth']:g}{side} --radius {n.get('radius', 0.5):g}"
              + (f" --mouth {n['mouth']:g}" if n.get("mouth") else "") + f" --into {board}"
              f"   (the board's edge must run {past:g} mm past {mine}: grow the board if it does not; no part or copper of yours in the notch)")


def _stamp_lines(a, refs, lcsc, bparts, block, name, source, record) -> int:
    """stamp by replay: the library block's put lines, its refs mapped to this copy's,
    carried out about the copy's root, which stays where the board put it; the block's
    harvested copper laid after when it has a board, else none."""
    from . import blockboard as bb, putlines
    ref_map, notes = bb.pair(refs, lcsc, bparts)            # copy ref -> block ref
    lines = putlines.mapped(record, {b: t for t, b in ref_map.items()})
    for n in notes:
        print(f"  {n}")
    bad = [r for r in lines if putlines.absolute(r)]
    if bad:
        raise SystemExit(f"{name}'s line {bad[0].lineno}, `put {putlines.command(bad[0])}`: a plain put is a spot on the block's "
                         f"own board and means nothing here; write it relative to a part already down (pcb put --help)")
    root = lines[0].refs[0][0] if putlines.is_root(lines[0]) else None
    rc = putlines.replay(a.file, lines, _put, lambda f: _keep(f, "stamp"), turned=True)
    if rc:
        print(f"undo: pcb back {a.file} before-stamp")
        return rc
    if source.is_file() and root:
        b2t = {t: b for t, b in ref_map.items()}
        for n in bb.stamp(a.file, b2t, source, anchor=root, move_parts=False):
            print(f"  {n}")
    else:
        print(f"  {name} has no board: placement only, no copper")
    print(a.file)
    print(f"next: pcb look {a.file} {root or ''}; pcb drc {a.file}")
    print(f"undo: pcb back {a.file} before-stamp")
    return 0


def _circuit_default(board: Path) -> dict | None:
    """The circuit file's `class Default` numbers, for a board or a run copy
    of it; None when there is no circuit file or no such line."""
    import importlib
    from .power import circuit_file
    c = circuit_file(board)
    if not c:
        return None
    try:
        said = importlib.import_module("sch.circuit").parse(c)
    except (ImportError, ValueError, SystemExit):
        return None
    return next((dict(nums) for name, nums, _nets in said.classes if name == "Default"), None)


def _rules(a) -> int:
    """The rules template into the project beside a KiCad board, then the DRC under it."""
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("rules is for a KiCad board's project")
    if a.list:
        for q in sorted(kicad.RULES_DIR.glob("*.json")):
            t = kicad.rules_template(q.stem)
            print(f"{q.stem}: {t.get('about', '')}")
        return 0
    if getattr(a, "part", None):
        # one part's own clearance, the form kicad.footprint_clearances reads (routing-detail.md)
        ref, mm = a.part
        try:
            mm = float(mm.removesuffix("mm"))
        except ValueError:
            raise SystemExit(f"rules --part REF MM: {a.part[1]!r} is not a clearance in mm")
        if not a.file.exists():
            raise SystemExit(f"no {a.file}")
        if ref not in kicad._fp_by_ref(kicad.sx.parse(a.file.read_text(encoding="utf-8"))[0]):
            raise SystemExit(f"rules --part: no {ref} on {a.file.name}")
        if mm < kicad.PART_FLOOR - 1e-9:
            raise SystemExit(f"rules --part: {mm:g} mm is under the {kicad.PART_FLOOR:g} mm (5 mil) floor")
        name = kicad.part_rule(a.file, ref, mm)
        print(f"  {a.file.with_suffix('.kicad_dru').name}: rule \"{name}\", {U.mil(mm)} from {ref}'s pads to anything")
        if not a.no_drc:
            for line in drc_report(a.file)[0]:
                print(line)
        return 0
    t = kicad.rules_template(a.template)
    pro = a.file.with_suffix(".kicad_pro")
    if not a.file.exists():
        # a template pair for KiCad's import dialog, which picks a board and reads the project beside it
        kicad.empty_board(a.file)
        print(f"  {a.file.name}: an empty board, for Board Setup > Import Settings from Another Board (pick this file)")
    said = _circuit_default(a.file)
    for line in kicad.apply_rules(pro, t, said):
        print(f"  {line}")
    # the template's Default is the fab's, not this board's: a chip whose own pads stand closer
    # than it takes made KiCad's DRC quote the chip (opamp-inverting's TLV9002, 0.65 mm pitch on
    # 0.5 mm pads). seed narrows it the same way; rules did not, so a rules run after a
    # seed undid the seed's class. The circuit file's own `class Default` line still wins.
    if a.file.exists() and not said:
        from . import minimums as M
        have = _default_class(pro)
        loaded = kicad.load(a.file)
        tw, cl = have.get("track_width", 0.2), have.get("clearance", 0.2)
        row, miss, good = M.check(loaded, tw, cl)
        if row is not None and good is not None and miss:
            _fit_default(a.file, good, row)
    if "pad_to_mask_clearance" in t and a.file.exists():
        mask = float(t["pad_to_mask_clearance"])
        before = _states(a.file) / f"{a.file.stem}.before-rules{a.file.suffix}"
        shutil.copyfile(a.file, before)
        if kicad.set_mask_expansion(a.file, mask):
            print(f"  rules: solder mask expansion {U.kicad(mask)}, in {a.file.name}'s Board Setup")
        else:
            before.unlink()
    print(pro)
    if not a.no_drc and a.file.exists():
        for line in drc_report(a.file)[0]:
            print(line)
    return 0


def _drc_silk(a) -> int:
    """KiCad's silk checks on a scratch copy whose project turns them on:
    counts by kind, the reference labels' findings quoted; exit 1 on one."""
    import collections, json, tempfile
    from . import kicad
    pro = a.project or a.file.with_suffix(".kicad_pro")
    with tempfile.TemporaryDirectory(prefix="pcb-drc-silk-") as tmp:
        board = Path(tmp) / f"{pro.stem}.kicad_pcb"
        shutil.copyfile(a.file, board)
        text = pro.read_text() if pro.exists() else '{"board": {"design_settings": {"rule_severities": {}}}}'
        d = json.loads(text)
        sev = d.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rule_severities", {})
        for k in ("silk_overlap", "silk_over_copper", "silk_edge_clearance"):
            sev[k] = "warning"
        board.with_suffix(".kicad_pro").write_text(json.dumps(d, indent=2))
        viol, why = kicad.drc(board, parity=False, refill=False)
    if why:
        raise SystemExit(f"drc --silk: {why}")
    silk = [(t, x) for _s, t, x in viol if t.startswith("silk")]
    label = [(t, x) for t, x in silk if re.search(r"\bReference\b", x)]
    counts = collections.Counter(t for t, _ in silk)
    lc = collections.Counter(t for t, _ in label)
    print(f"{a.file.name}: KiCad's silk checks, on for this run")
    for t in ("silk_overlap", "silk_over_copper", "silk_edge_clearance"):
        print(f"  {t:22} {counts.get(t, 0):4}   reference labels {lc.get(t, 0)}")
    for t, x in label:
        print(f"  {t}: {x}")
    print(f"  {len(label)} on a reference label, {len(silk) - len(label)} on other silk (footprint outlines, text)")
    _silk_on_pads(a.file)
    return 1 if label else 0


def _silk_on_pads(board: Path) -> int:
    """The tally's silk line: footprint outline silk on a pad, what `pcb silk --trim` would cut (KiCad's
    silk_over_copper, which the house projects set to ignore, so KiCad's own count above never shows it:
    the dock went to the author with 28, 12/14). Printed in every drc; the count."""
    from . import silktrim
    rep = silktrim.find(board)
    n = silktrim.total(rep)
    if not n:
        print("  silk on a pad: none (footprint outlines, each 0.1 mm off every other part's pad)")
        return 0
    print(f"  SILK ON A PAD: {n} footprint outline shape(s) on {len(rep)} part(s) print on a pad or within 0.1 mm of one "
          f"(KiCad's silk_over_copper, ignored by the project so not counted above); pcb fab refuses it:")
    for line in silktrim.lines(rep, False):
        print("  " + line.replace("BOARD", str(board)))
    print(f"    move the part off the pad (pcb put, a relative line); pcb silk {board} --trim only for a part that cannot move")
    return n


def _refill(a) -> int:
    """pcb refill BOARD: KiCad fills every pour and the board is saved filled.
    Its own verb: it lived only inside pcb drc, so a session
    that wanted fresh fills for a look or a review went hunting for it."""
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("refill takes a KiCad board (.kicad_pcb)")
    lock = a.file.with_name(f"~{a.file.name}.lck")
    if lock.exists() and not a.force:
        raise SystemExit(f"{a.file.name} is open in KiCad ({lock.name}): a save there writes its own fills over these. "
                         "Fill in the window (Edit > Fill All Zones, B), or close the board; --force fills the file anyway")
    _keep(a.file, "refill")
    from . import kicad
    zones, why = kicad.refill(a.file)
    if why:
        raise SystemExit(why)
    print(f"{a.file.name}: {len(zones)} pour(s) filled by KiCad and saved")
    empty = 0
    for net, lay, n in zones:
        print(f"  {net or 'no net':16} {lay:12} {n} piece(s)" + ("  FILLED TO NOTHING" if n == 0 else ""))
        empty += n == 0
    return 1 if empty else 0


def _drc(a) -> int:
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("drc takes a KiCad board (.kicad_pcb)")
    if a.silk:
        return _drc_silk(a)
    # kicad-cli takes the severities from NAME.kicad_pro beside NAME.kicad_pcb,
    # by name. A board saved away from its project -- a scratch copy -- is
    # judged on KiCad's defaults, which a project overrides: the test board's
    # ignores courtyards_overlap, and eight candidate spots for R114 each read
    # four overlaps that were never R114's. Said out loud, or --project
    import tempfile
    from . import kicad
    if a.project and a.parity:
        raise SystemExit("--parity reads the sheet beside the board; not with --project")
    board, tmp = a.file, None
    refill = not a.no_refill
    pro = a.file.with_suffix(".kicad_pro")
    if a.project:
        tmp = Path(tempfile.mkdtemp(prefix="pcb-drc-"))
        board = tmp / f"{a.project.stem}.kicad_pcb"
        shutil.copyfile(a.file, board)
        for q in (a.project, a.project.with_suffix(".kicad_prl")):
            if q.exists():
                shutil.copyfile(q, tmp / q.name)
    elif not pro.exists():
        print(f"  no {pro.name} beside this board: KiCad's default severities, not the design's; "
              f"a copy checks against its project with --project NAME.kicad_pro", file=sys.stderr)
    elif not kicad.floors(pro):
        # a project emptied of its floors reads as a project: the severities
        # are there and the minimums are KiCad's own, so routed copper comes
        # back as track_width and clearance errors
        print(f"  {pro.name} carries no copper floors: the minimums below are KiCad's, not the fab's; "
              f"pcb rules {a.file} --template jlc-2layer writes them", file=sys.stderr)
    print(f"{a.file.name}: KiCad DRC" + (", schematic parity" if a.parity else "") + (", pours refilled" if refill else ", pours as saved")
          + (f", severities of {a.project.name}" if a.project else ""))
    try:
        lines, data, n = drc_report(board, parity=a.parity, refill=refill, quote_all=a.all)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    if tmp is not None:                              # the copy judged is gone: the lines name the board asked about
        lines = [l.replace(str(board), str(a.file)) for l in lines]
        if data.get("gaps"):
            data["gaps"]["board"] = str(a.file)
    for line in lines:
        print(line)
    from . import netcheck, reroute
    a.open_nets = sorted({m.group(1) for f in data.get("findings", []) if f["type"] == "unconnected_items" for m in [netcheck._DRC_NET.search(f["text"])] if m})
    import re as _re
    # the pads KiCad names at an open connection (`Pad 2 [NET] of U31 on F.Cu`), REF.NUM each, for pcb free --pin
    a.open_pads = list(dict.fromkeys(f"{ref}.{num}" for f in data.get("findings", []) if f["type"] == "unconnected_items"
                                     for num, ref in _re.findall(r"Pad (\S+) \[[^\]]*\] of (\S+) on ", f["text"])))
    if a.open_nets and getattr(a, "hint", True) and reroute.has_tracks(a.file):
        print(f"  next, for the unrouted: {reroute.command(a.file, a.open_nets)}  (those nets lifted and routed again, every other net kept)")
    _silk_on_pads(a.file)
    if not a.project:
        for line in _parity_names(a.file):
            print(line)
    from . import house
    print(house.grade(a.file, a.ground_stub))
    if a.o:
        import json
        a.o.parent.mkdir(parents=True, exist_ok=True)
        a.o.write_text(json.dumps(data, indent=1))
        print(a.o)
    return 1 if n and not a.all else 0


def _manual(verb: str) -> str:
    """The verb's entries in MANUAL: every `pcb VERB ...` line and the
    continuation lines under it. `pcb VERB --help` prints them; the
    module docstring (`pcb --help`, `tools pcb`) is one line per verb."""
    out, take = [], False
    for line in MANUAL.splitlines():
        s = line.strip()
        if s.startswith(f"pcb {verb} ") or s == f"pcb {verb}":
            take = True
            out.append(line)
        elif take and line.startswith("        ") and not s.startswith("pcb "):
            out.append(line)
        else:
            take = False
    return "\n".join(out)


def _diff(a) -> int:
    """What changed between two saves of a KiCad board, through the board
    reader: parts added, gone and moved, tracks and vias per net, and the
    block map when both boards carry one. Writes nothing. The fingerprint
    script this replaces was written six times in one night and wrong
    three of them."""
    import json
    import math
    from collections import Counter
    from . import kicad
    for q in (a.a, a.b):
        if q.suffix.lower() != ".kicad_pcb":
            raise SystemExit(f"{q}: diff is for two KiCad boards")
    gone = [q for q in (a.a, a.b) if not q.is_file()]
    if gone:                                        # was a traceback out of the reader
        have = next((q for q in (a.a, a.b) if q.is_file()), None)
        raise SystemExit("diff: no such file: " + ", ".join(map(str, gone))
                         + (f"; pcb keep {have} lists that board's saved states" if have else ""))
    A, B = kicad.load(a.a), kicad.load(a.b)
    def parts(bd):
        return {c.ref: (round(c.x, 3), round(c.y, 3), round(math.degrees(c.angle)) % 360, c.side) for c in bd.components}
    def copper(bd):
        segs = [t for t in bd.traces if t.points[0][:2] != t.points[1][:2]]
        return Counter(bd.nets.get(t.net, f"?{t.net}") for t in segs), (len(bd.traces) - len(segs)) // len(bd.through())   # a via is a zero-length trace per copper layer
    pa, pb = parts(A), parts(B)
    added, gone = sorted(set(pb) - set(pa)), sorted(set(pa) - set(pb))
    moved = [r for r in sorted(set(pa) & set(pb)) if pa[r] != pb[r]]
    na, va = copper(A)
    nb, vb = copper(B)
    print(f"{a.a.name} -> {a.b.name}")
    print(f"  parts {len(pa)} -> {len(pb)}" + (f"; added {' '.join(added)}" if added else "")
          + (f"; gone {' '.join(gone)}" if gone else "") + f"; moved {len(moved)}")
    for r in moved:
        (x0, y0, d0, s0), (x1, y1, d1, s1) = pa[r], pb[r]
        print(f"    {r:6s} ({x0:g}, {y0:g}) {d0:g} {s0} -> ({x1:g}, {y1:g}) {d1:g} {s1}")
    # a part that stayed whose pads moved: a footprint redrawn about a new origin and swapped in place
    ca, cb = {c.ref: c for c in A.components}, {c.ref: c for c in B.components}
    shifts: dict = {}
    for r in sorted(set(pa) & set(pb)):
        if r in moved:
            continue
        qa = sorted((p.number, round(p.x, 3), round(p.y, 3)) for p in ca[r].pads)
        qb = sorted((p.number, round(p.x, 3), round(p.y, 3)) for p in cb[r].pads)
        if qa == qb:
            continue
        d = {(round(y[1] - x[1], 3), round(y[2] - x[2], 3)) for x, y in zip(qa, qb)} if [x[0] for x in qa] == [y[0] for y in qb] else set()
        shifts.setdefault(d.pop() if len(d) == 1 else None, []).append(r)
    if shifts:
        print(f"  pads moved under {sum(len(v) for v in shifts.values())} part(s) that stayed")
        for d, refs in shifts.items():
            print(f"    {' '.join(refs)}: " + (f"every pad by ({d[0]:g}, {d[1]:g})" if d else "pads changed"))
    print(f"  tracks {sum(na.values())} -> {sum(nb.values())}; vias {va} -> {vb}")
    changed = sorted(n for n in set(na) | set(nb) if na.get(n, 0) != nb.get(n, 0))
    if changed:
        print(f"  nets whose track count changed: {len(changed)}")
        for n in changed:
            print(f"    {n}: {na.get(n, 0)} -> {nb.get(n, 0)}")
    ba, bb = _work(a.a) / "blocks.json", _work(a.b) / "blocks.json"
    if ba.exists() and bb.exists():
        xa, xb = json.loads(ba.read_text()).get("blocks", {}), json.loads(bb.read_text()).get("blocks", {})
        if xa != xb:
            g, new = sorted(set(xa) - set(xb)), sorted(set(xb) - set(xa))
            ch = sorted(k for k in set(xa) & set(xb) if set(xa[k]) != set(xb[k]))
            few = lambda names: " ".join(names[:8]) + (f" ... {len(names)} in all" if len(names) > 8 else "")
            print(f"  blocks {len(xa)} -> {len(xb)}" + (f"; gone {few(g)}" if g else "")
                  + (f"; new {few(new)}" if new else "") + (f"; changed {few(ch)}" if ch else ""))
    return 0


def _kept(file: Path) -> dict[str, Path]:
    """Every saved state of this board (_states: build/pcb, or beside a run-folder board), by name:
    NAME.<name><suffix>, the before-<verb> copies included."""
    w = _states(file)
    head, tail = file.stem + ".", file.suffix
    return {p.name[len(head):-len(tail)]: p for p in sorted(w.glob(f"{head}*{tail}")) if p.name.endswith(tail)}


def _keep_cmd(a) -> int:
    import datetime, filecmp
    kept = _kept(a.file)
    if not a.name:
        if not kept:
            print(f"nothing kept for {a.file.name} under {_states(a.file)}")
        for name, p in kept.items():
            st = p.stat()
            when = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            same = filecmp.cmp(p, a.file, shallow=False)
            print(f"  {name:20} {when}  {st.st_size / 1024:7.1f} KB" + ("   = the board now" if same else ""))
        return 0
    if "/" in a.name or "." in a.name or not a.name:
        raise SystemExit(f"a checkpoint name has no dot and no slash: {a.name!r}")
    dst = _states(a.file) / f"{a.file.stem}.{a.name}{a.file.suffix}"
    said = ""
    if dst.exists() and not a.force and not filecmp.cmp(dst, a.file, shallow=False):
        # a name already kept is replaced, the old one kept under its date: a copied design carried
        # 19 kept names and `pcb keep BOARD placed` refused (midi dry run)
        when = datetime.datetime.fromtimestamp(dst.stat().st_mtime).strftime("%Y%m%d-%H%M")
        old, n = f"{a.name}-{when}", 2
        while old in kept:
            old, n = f"{a.name}-{when}-{n}", n + 1
        dst.rename(dst.with_name(f"{a.file.stem}.{old}{a.file.suffix}"))
        said = f"  (the {a.name} it replaced is {old}: pcb back {a.file} {old})"
    shutil.copyfile(a.file, dst)
    print(f"{dst}{said}")
    return 0


def _back(a) -> int:
    import filecmp
    kept = _kept(a.file)
    if a.name not in kept:
        raise SystemExit(f"no checkpoint {a.name!r} for {a.file.name}; kept: " + (" ".join(kept) or "none"))
    src = kept[a.name]
    if filecmp.cmp(src, a.file, shallow=False):
        print(f"{a.file}: already {a.name}, byte for byte")
        return 0
    _keep(a.file, "back")
    shutil.copyfile(src, a.file)
    print(f"{a.file}: {a.name} ({src.name}); the board it replaced is before-back")
    return 0


LOOK_DOC = """The board as it will look: white ground, top pads light red under solid red top tracks, the bottom's
copper pale blue beneath, vias grey rings, the real silk in black, the connections still open as thin grey
lines, a small ref for a part its silk does not name. Pours, inner layers, courtyards, keepouts and pad
numbers are left out. The silk is always in the first picture; looking again another way is part of
looking, takes about a second, and goes to its own file beside the first:

    pcb look BOARD                              the whole board
    pcb look BOARD U7 --hide silk               U7's window, the copper bare
    pcb look BOARD U7 --show pours              the pours and planes as filled, hatched when not ground
    pcb look BOARD " 40,-23,18,12" --hide top   a window (x,y,w,h, board frame), the bottom alone in full blue
    pcb look BOARD --layer in1                  inner layer 1 alone, its pours, mm ticks
    pcb look BOARD U7 --lit U7.13,SDA           those nets alone in colour (a pad means its net), the rest grey, a key

--show and --hide take names, comma-separated, combined freely; nothing is remembered between looks.
"""


def look_cmd(board: Path, what: str | None, show=(), hide=(), layer: str | None = None, px: float | None = None, lit: str | None = None) -> str:
    """The `pcb look` line for a window another way, quoted to paste: a window with a negative x gets
    its leading space, and a board's path the shell would split (a folder with a space) is one word."""
    w = "" if not what else (f' " {what}"' if "," in what else f" {what}")
    return (f"pcb look {shlex.quote(str(board))}{w}" + (f" --px {px:g}" if px else "") + (f" --layer {layer}" if layer else "") + (f" --show {','.join(show)}" if show else "")
            + (f" --hide {','.join(hide)}" if hide else "") + (f" --lit {lit}" if lit else ""))


def look_lines(b, board: Path, what: str | None, clip, on: set, secs: float | None = None, px: float | None = None, lit: str | None = None) -> list[str]:
    """Two or three lines under a picture: what is in it, what is left out, and `pcb look` lines for
    the same window another way (the author 12/15: looking again must be obvious, cheap and encouraged,
    the silk picture first). The offers suit the window: pours when it has any, the inner layers on
    four layers, the copper without its silk always, the bottom alone when it has bottom copper."""
    from .render import open_ratlines, CU_NAME
    x0, y0, x1, y1 = clip
    inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
    lays = {q[2] for t in b.traces for q in t.points if inside(q[0], q[1])}
    pours = sorted({(p.layer, b.nets.get(p.net, "?")) for p in b.pours if p.fills and any(inside(x, y) for f in p.fills for x, y in f[::max(1, len(f) // 40)])}
                   | {(p.layer, b.nets.get(p.net, "?")) for p in b.pours if any(inside(x, y) for x, y in p.points)})
    four = any(p.layer >= 2 for p in b.pours) or any(l >= 2 for l in lays)
    opens = [r for r in open_ratlines(b, box=clip) if inside(*r[1]) or inside(*r[2])] if "ratlines" in on else []
    words = {"top": "top copper", "bottom": "bottom copper", "in1": "inner 1", "in2": "inner 2", "vias": "vias", "silk": "silk",
             "refs": "refs the silk leaves out", "pours": "pours", "courtyards": "courtyards", "keepouts": "keepouts", "numbers": "pad numbers"}
    shown = [words[n] for n in VIEW if n in on and n in words]
    if opens:
        shown.append(f"{len(opens)} open connection(s) as grey lines")
    out = ["  shows: " + ", ".join(shown)]
    left = [words[n] for n in ("pours", "in1", "in2", "courtyards", "keepouts", "numbers", "silk") if n not in on and (n not in ("in1", "in2") or four) and (n != "pours" or b.pours)
            and (n != "keepouts" or getattr(b, "keepouts", None))]
    if left:
        pn = sorted({n for _l, n in pours})
        out.append("  left out: " + ", ".join(w + (f" ({', '.join(pn[:4])}{'...' if len(pn) > 4 else ''})" if w == "pours" and pn else "") for w in left))
    # the window's own command once, then what to add: the board's path four times over hid the choices
    base = look_cmd(board, what, px=px, lit=lit)
    offers = [("--hide silk", "silk off")] if "silk" in on else [("nothing", "the silk back")]
    if pours and "pours" not in on:
        offers.append(("--show pours", "the pours"))
    if 1 in lays and "top" in on:
        offers.append(("--hide top", "bottom alone"))
    if four:
        offers += [("--layer in1", "inner 1"), ("--layer in2", "inner 2")]
    if "courtyards" not in on and not lays:
        offers.append(("--show courtyards", "courtyards"))
    if "numbers" not in on:
        offers.append(("--show numbers", "pad numbers"))
    if lays and not lit:
        offers.append(("--lit NET,REF.PIN", "those nets in colour, the rest grey"))
    # the true figure: this process's whole run so far, interpreter and board load included
    secs = time.monotonic() - _T0 + 0.3 if secs is None else secs      # + the interpreter and imports before _T0
    t = f"about {secs:.1f} s each" if secs >= 1 else "under a second each"
    out.append(f"  look again, {t}: {base}")
    out.append("    and add: " + " | ".join(f"{f} ({w})" for f, w in offers) + "; --show and --hide mix")
    return out


def look_lit(b, arg: str) -> list[tuple[int, str]]:
    """--lit's names as [(net id, what was asked)]: a net by its name, else REF.PIN for that pad's net;
    one that is neither stops, saying which."""
    ids = {name: n for n, name in b.nets.items() if name}
    out, bad = [], []
    for w in (x.strip() for x in arg.split(",")):
        if not w:
            continue
        net = ids.get(w)
        if net is None and "." in w:
            ref, pin = w.rsplit(".", 1)
            c = b.component(ref)
            net = next((p.net for p in c.pads if p.number == pin and p.net >= 0), None) if c else None
            if c and net is None:
                bad.append(f"{w}: " + (f"{ref} has no pad {pin}" if not any(p.number == pin for p in c.pads) else "that pad is on no net"))
                continue
        if net is None:
            bad.append(f"{w}: not a net of this board, nor REF.PIN of a part on it")
        elif net not in [n for n, _ in out]:
            out.append((net, w))
    if bad:
        raise SystemExit("pcb look --lit: " + "; ".join(bad) + " (pcb nets BOARD lists the nets)")
    return out


def look_view(show: str, hide: str, layer=None) -> tuple[list, list, set]:
    """--show and --hide as lists, and the names the picture draws; an unknown name stops with the list."""
    from .render import view
    sh = [n.strip() for n in (show or "").split(",") if n.strip()]
    hi = [n.strip() for n in (hide or "").split(",") if n.strip()]
    try:
        return sh, hi, view(sh, hi, layer)
    except ValueError as e:
        raise SystemExit("pcb look: " + str(e) + "\n" + "\n".join(f"  {n:11} {d}{'  (on by default)' if n in VIEW_DEFAULT else ''}" for n, d in VIEW.items()))


def _write_look(out: Path, svg: str) -> None:
    """A look's drawing to `out`: an SVG, and its PNG beside it when
    rsvg-convert is here; -o NAME.png is that PNG at 2000 px wide, the SVG
    beside it (until it wrote SVG under the .png name)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    png = out.suffix.lower() == ".png"
    svg_path = out.with_suffix(".svg") if png else out
    svg_path.write_text(svg)
    conv = _rsvg() or (shutil.which("rsvg-convert") if png else None)
    if png and conv is None:
        raise SystemExit(f"-o {out.name} wants rsvg-convert; the drawing is at {svg_path}")
    if not png:
        print(out)
    if conv and out.suffix.lower() in (".svg", ".png"):
        subprocess.run([conv, *(["-w", "2000"] if png else []), str(svg_path), "-o", str(out.with_suffix(".png"))], check=png)
        print(out.with_suffix(".png"))


def _redraw(out: Path, b, title_extra: str = "", notes=()) -> None:
    clip, name = _window(b, None)
    px = min(10.0, 2000.0 / max(1e-6, clip[2] - clip[0]))
    tile = _work(out) / "tiles" / "look-board.svg"
    tile.parent.mkdir(parents=True, exist_ok=True)
    tile.write_text(to_svg(b, clip, px, f"{out.name}  board  {px:g} px/mm  {title_extra}", list(b.guesses) + list(notes)))
    conv = _rsvg()
    if conv:
        subprocess.run([conv, str(tile), "-o", str(tile.with_suffix(".png"))], check=False)
        print(tile.with_suffix(".png"))


def _near(a) -> int:
    """Gaps, via fits and what walls off a run, as text."""
    import json
    from . import near as N
    b = _load(a.file)
    from . import kicad
    r = kicad.rules(a.file)
    via = a.via or None
    pro = a.file.with_suffix(".kicad_pro")
    if via is None and pro.exists():
        try:
            d = json.loads(pro.read_text())
            # a bare --via is the board's via, the Default net class's (what pcb via lays); else the board's minimum
            cls = next((c for c in (d.get("net_settings") or {}).get("classes", []) if c.get("name") == "Default"), {})
            via = (cls.get("via_diameter") if a.via == 0 else None) or d["board"]["design_settings"]["rules"].get("min_via_diameter")
        except (KeyError, ValueError):
            pass
    via = via or 0.6
    for n in r.notes:
        print(f"  {n}")
    allit = N.items(b)
    tgt, net = N.target(b, a.what, allit)
    layers = (_layer_arg(b, a.layer),) if a.layer else tgt.layers
    lname = lambda ls: "/".join(b.layers.get(l, str(l)) for l in ls)
    flag = lambda g, it: "" if it.kind == "keepout" and g > 0 else ("  INSIDE" if it.kind == "keepout" else ("  TOO CLOSE" if g < r.clearance else ""))
    if a.to:
        tgt2, net2 = N.target(b, a.to, allit)
        net = net or net2
        rows, A, Bp, L = N.along(tgt, tgt2, allit, r.width, r.clearance, layers, net)
        print(f"run {a.what} ({A[0]:.3f}, {A[1]:.3f}) -> {a.to} ({Bp[0]:.3f}, {Bp[1]:.3f}), {L:.2f} mm, {U.mil(r.width)} wide on {lname(layers)}"
              + (f", net {net}" if net else ""))
        if not rows:
            print("  clear: nothing within the clearance; pcb wire lays it")
        for t, g, it in rows:
            print(f"  at {t:6.2f} mm  {it.kind:7s} {it.name:18s} {it.net if it.kind in ('pad',) else '':14s} gap {U.mil(g)}  {it.where}")
        return 0
    print(f"{tgt.kind} {tgt.name}" + (f" net {net}" if net else "") + (f"  {tgt.where}" if tgt.where else "") + f"  on {lname(tgt.layers)}")
    rows = N.around(b, tgt, tgt.name if tgt.kind == "part" else "", allit, a.r, layers)
    print(f"within {a.r:g} mm on {lname(layers)}, edge to edge in mil; clearance {U.mil(r.clearance)}:")
    for g, it in rows:
        same = "  same net" if net and it.net == net and it.kind != "keepout" else ""
        label = it.name if it.kind in ("pad", "keepout", "edge") else it.net
        netcol = it.net if it.kind == "pad" else ""
        print(f"  {U.num(g):>6}  {it.kind:7s} {label:18s} {netcol:14s} {lname(it.layers):11s} {it.where}{same}{'' if same else flag(g, it)}")
    if not rows:
        print("  nothing")
    if tgt.kind == "point":
        ok, blk = N.via_fit(tgt, allit, via, r.clearance)
        if ok:
            print(f"via {U.mil(via)} fits here (every net's copper counted)")
        else:
            print(f"via {U.mil(via)} does not fit here: " + "; ".join(f"{it.kind} {it.name if it.kind != 'track' else it.net} {U.mil(g)}" for g, it in blk[:4]))
            best = N.nearest_fit(tgt, allit, via, r.clearance)
            print(f"  nearest fit: ({best[1]:.2f}, {best[2]:.2f}), {best[0]:.2f} mm away" if best else "  no fit within 3 mm")
    elif tgt.kind == "pad" and a.via is not None:
        spots, nb = N.via_spots(b, tgt, allit, via, r.clearance)
        away = f", away from {nb}" if nb else ""
        print(f"a {U.mil(via)} {net} via beside {tgt.name}, outboard{away}, nearest first (board frame):" if spots
              else f"no spot a {U.mil(via)} {net} via fits beside {tgt.name} outboard{away} within 2 mm")
        for d, x, y in spots:
            print(f"  ({x:.2f}, {y:.2f})  {d:.2f} mm from the pad centre")
    elif tgt.kind == "pad":
        (cx, cy) = N._centre(tgt)
        p = N.Item("point", "", "", (0, 1), [((cx, cy), (cx, cy))])
        best = N.nearest_fit(p, allit, via, r.clearance, net)
        print(f"nearest spot a {U.mil(via)} {net} via fits (none is there now): ({best[1]:.2f}, {best[2]:.2f}), {best[0]:.2f} mm from the pad centre" if best
              else f"no spot a {U.mil(via)} {net} via fits within 3 mm of the pad")
    return 0


def _wire(a) -> int:
    """A trace per pair, two pads of one net: straight, an L, one 45-degree
    bend, or A* at 0, 45 and 90 degrees on one layer. Batches allowed since
    Each pair claims for the next."""
    from . import power, route
    kic = a.file.suffix.lower() == ".kicad_pcb"
    if a.lock:
        if a.pairs or a.near or not kic:
            raise SystemExit("--lock takes a KiCad board alone: every run already on it locked")
        from . import kicad
        out = a.o or a.file
        if not a.o:
            _keep(a.file, "lock")
        got = kicad.lock_laid(a.file, out)
        print(f"  {sum(got.values())} track(s) and via(s) locked, so the router keeps them: "
              + (" ".join(f"{n} {k}" for n, k in sorted(got.items())) or "none unlocked on the board"))
        print(out)
        return 0
    if a.near:
        if a.pairs or a.hv or a.through:
            raise SystemExit("--near takes its pairs from the circuit file: no PAIRS, --hv or --through with it")
        if a.width:
            raise SystemExit("--near lays each net at its class width; a width is a `class NAME WIDTH NETS` line in the "
                             "circuit file, onto the board by pcb update")
        if not kic:
            raise SystemExit("--near is for a KiCad board")
        return _wire_near(a)
    if a.path:
        if a.pairs or a.hv or a.through or not kic:
            raise SystemExit("--path is the whole instruction: no PAIRS, --hv or --through with it, on a KiCad board")
        if a.layer:
            raise SystemExit("--path names its own layers (top | bottom inside --path): no --layer with it")
        return _wire_path(a)
    pairs = [q.split() for q in (a.pairs or "").split(";") if q.split()]
    if not pairs:
        raise SystemExit("wire takes pairs: \"U1.22 C1.1; U1.23 C2.1\", or --near")
    if not a.o:
        _keep(a.file, "wire")
    b = _load(a.file)
    from . import kicad
    r0 = kicad.rules(a.file)
    r = type(r0)(a.width or r0.width, a.clearance or r0.clearance, r0.notes)
    for n in r.notes:
        print(f"  {n}")
    cl = route.Claims(b, r)
    cu, failed = power.Copper(), 0
    net_id = {}
    for k, v in b.nets.items():
        net_id.setdefault(v, k); net_id.setdefault(v.lstrip("/"), k)
    for w in pairs:
        if len(w) != 2:
            print(f"  cannot read {' '.join(w)!r}: two pads, PAD PAD, or a pad and its net, PAD NET"); failed += 1; continue
        if w[1] in net_id and not a.through and not a.hv:
            failed += _wire_to_net(a, b, r, cl, cu, w[0], net_id[w[1]], kic)
            continue
        if w[1] in net_id and a.through and kic and len(pairs) == 1:
            # PAD NET --through X,Y ...: the last leg ends on the nearest landing of the net's copper
            # outside what PAD already reaches, on the last leg's layer (a VBAT island rejoined to its
            # bottom track by a via, control board)
            c1, p1 = route.find_pad(b, w[0])
            if p1.net != net_id[w[1]]:
                print(f"  {w[0]} is on {b.nets.get(p1.net, '-')}, not {w[1]}"); failed += 1; continue
            nc = _NetCopper(b, p1.net, cu.segments)
            own = nc.find(w[0])
            keys = [n for n, _p in nc.pads] + [("s", k) for k in range(len(nc.segs))] + [("v", k) for k in range(len(nc.vias))]
            roots = {nc.find(k) for k in keys} - {own}
            last = 1 - (1 if p1.side == "Bottom" else 0) if len(a.through) % 2 else (1 if p1.side == "Bottom" else 0)

            class _From:
                pass
            src = _From()
            src.x, src.y = (float(v) for v in a.through[-1].split(",")[:2])
            src.side = "Bottom" if last else "Top"
            lands = [ld for _d, ld in nc.landings(src, roots=roots, pads=False) if ld.side in ("Both", src.side)]
            if not lands:
                print(f"  {w[0]} -> {w[1]}: no track or via of {w[1]} outside the copper {w[0]} reaches, on {b.layers.get(last)}"); failed += 1; continue
            p2 = lands[0]
            w = [w[0], f"{p2.on} at {p2.x:.2f},{p2.y:.2f}"]
        else:
            (c1, p1), (c2, p2) = route.find_pad(b, w[0]), route.find_pad(b, w[1])
        if p1.net != p2.net or p1.net < 0:
            print(f"  {w[0]} and {w[1]} are not on one net ({b.nets.get(p1.net, '-')} / {b.nets.get(p2.net, '-')})"); failed += 1; continue
        if a.layer:
            lay = 1 if a.layer.lower() in ("b.cu", "bottom", "b") else 0
            if (lay == 0 and "Bottom" in (p1.side, p2.side)) or (lay == 1 and "Top" in (p1.side, p2.side)):
                print(f"  {w[0]} -> {w[1]}: a pad is not on {a.layer}"); failed += 1; continue
        else:
            lay = 1 if p1.side == "Bottom" or p2.side == "Bottom" else 0
        if a.through:
            if not kic or len(pairs) != 1:
                print(f"  {w[0]} -> {w[1]}: --through takes one pair, on a KiCad board"); failed += 1; continue
            class _At:
                def __init__(s, x, y): s.x, s.y = x, y
            stops = [p1] + [_At(*(float(v) for v in q.split(",")[:2])) for q in a.through] + [p2]
            for st in stops[1:-1]:
                st.net = p1.net                        # a leg off a via: the net's own copper is no obstacle
            names = [w[0]] + [f"via {q}" for q in a.through] + [w[1]]
            lay0 = 1 if p1.side == "Bottom" else 0
            legs, ok = [], True
            for k, (s0, s1) in enumerate(zip(stops, stops[1:])):
                lay = lay0 if k % 2 == 0 else 1 - lay0
                path, how = route.wire(cl, s0, s1, (w[0], w[1]), lay)
                if path is None:
                    print(f"  {names[k]} -> {names[k + 1]} on {b.layers.get(lay)}: {how}")
                    print(f"  next: pcb near {a.file} {names[k].removeprefix('via ') if k else w[0]} {names[k + 1].removeprefix('via ') if k + 1 < len(names) - 1 else w[1]} --layer {'bottom' if lay else 'top'}")
                    ok = False; break
                legs.append((lay, path, how))
            if not ok:
                failed += 1; continue
            if (1 if p2.side == "Bottom" else 0) != legs[-1][0] and p2.side != "Both":
                print(f"  {w[0]} -> {w[1]}: {len(a.through)} via(s) end on {b.layers.get(legs[-1][0])}, {w[1]} is on {p2.side}; add or drop a point"); failed += 1; continue
            mm = sum(__import__('math').dist(p, q) for _, path, _ in legs for p, q in zip(path, path[1:]))
            print(f"  {w[0]} -> {w[1]} ({b.nets[p1.net]}): {len(a.through)} via(s), {mm:.2f} mm: " + "; ".join(f"{b.layers.get(l)} {h}" for l, _, h in legs))
            for lay, path, _ in legs:
                cu.segments += [(p[0], p[1], q[0], q[1], lay, r.width, p1.net) for p, q in zip(path, path[1:])]
                for p, q in zip(path, path[1:]):
                    cl._claim_seg(lay, *p, *q, r.width + r.clearance, "trace", net=p1.net)
            cu.vias += [(st.x, st.y, p1.net) for st in stops[1:-1]]
            continue
        if a.hv:
            if not kic:
                print(f"  {w[0]} -> {w[1]}: --hv lays vias, which this writes only on a KiCad board"); failed += 1; continue
            pts, vias, how = route.wire_hv(cl, p1, p2, (w[0], w[1]), 0 if a.hv == "top" else 1, a.via / 2)
            if pts is None:
                print(f"  {w[0]} -> {w[1]}: {how}")
                print(f"  next: pcb near {a.file} {w[0]} and pcb near {a.file} {w[1]} give each pad's nearest via spot; "
                      f"pcb wire {a.file} \"{w[0]} {w[1]}\" --through X,Y X,Y lays the hop through them")
                failed += 1; continue
            mm = sum(__import__('math').dist(p[:2], q[:2]) for p, q in zip(pts, pts[1:]))
            print(f"  {w[0]} -> {w[1]} ({b.nets[p1.net]}): {how}, {mm:.2f} mm, horizontal on {b.layers.get(0 if a.hv == 'top' else 1)}")
            cu.segments += [(p[0], p[1], q[0], q[1], p[2], r.width, p1.net) for p, q in zip(pts, pts[1:])]
            cu.vias += [(x, y, p1.net) for x, y in vias]
            for p, q in zip(pts, pts[1:]):
                cl._claim_seg(p[2], p[0], p[1], q[0], q[1], r.width + r.clearance, "trace", net=p1.net)
            for x, y in vias:
                for lay in (0, 1):
                    cl._claim_seg(lay, x, y, x, y, a.via / 2 + r.clearance, "trace", net=p1.net)
            continue
        path, how = route.wire(cl, p1, p2, (w[0], w[1]), lay)
        if path is None:
            print(f"  {w[0]} -> {w[1]}: {how}")
            print(f"  next: pcb near {a.file} {w[0]} {w[1]} --layer {'bottom' if lay else 'top'} names what is in the way; "
                  f"pcb wire {a.file} \"{w[0]} {w[1]}\" --hv tries two layers; pcb near {a.file} {w[0]} finds a via spot beside the pad")
            failed += 1; continue
        print(f"  {w[0]} -> {w[1]} ({b.nets[p1.net]}): {how}, {sum(__import__('math').dist(p, q) for p, q in zip(path, path[1:])):.2f} mm on {b.layers.get(lay, lay)}")
        cu.segments += [(p[0], p[1], q[0], q[1], lay, r.width, p1.net) for p, q in zip(path, path[1:])]
        for p, q in zip(path, path[1:]):
            cl._claim_seg(lay, *p, *q, r.width / 2 + r.clearance + r.width / 2, "trace", net=p1.net)
    out = a.o or a.file
    if kic and cu.segments:
        from . import kicad
        # unlocked: a router may move them; --lock asks for the lock
        kicad.add_copper(a.file, out, cu, drill=a.drill, via=a.via, names=b.nets)
        print(out)
        _redraw(out, _load(out))
        for line in drc_report(out)[0]:
            print(line)
    return 1 if failed else 0


def _wire_path(a) -> int:
    """Copper laid exactly where it is told, for a pattern that is known and not searched for (the panel backbone's
    select bus and returns, 11/14, the author: "mux pin selection, placement and orientation for select lines ... find that
    arrangement and do it"). Each path starts on a pad and is on that pad's net and layer; then, in order: a point
    X,Y (board frame, mm, Y up) is a straight run to it; `via` is a via where the path stands, and the layer word
    after it (top | bottom) the layer it goes on with; a pad ends a run on its centre. Nothing is searched, moved or
    refused for clearance here: DRC after says what the pattern got wrong."""
    from . import kicad, power, route
    b = _load(a.file)
    r0 = kicad.rules(a.file)
    width = a.width or r0.width
    cu, n_paths = power.Copper(), 0
    for text in [q.split() for q in a.path.split(";") if q.split()]:
        if "@" in text[0]:
            # NET@X,Y: a path that starts on that net's copper at a point, on top until a layer word (a second
            # via beside one already down has no pad to start on)
            from types import SimpleNamespace
            name, _, at = text[0].partition("@")
            ids = [i for i, n in b.nets.items() if n == name]
            if not ids:
                raise SystemExit(f"--path: no net {name} on the board")
            px, py = (float(v) for v in at.split(","))
            p1 = SimpleNamespace(net=ids[0], x=px, y=py, side="Top")
        else:
            c1, p1 = route.find_pad(b, text[0])
        if p1.net < 0:
            raise SystemExit(f"--path: {text[0]} is on no net")
        x, y, lay = p1.x, p1.y, (1 if p1.side == "Bottom" else 0)
        for tok in text[1:]:
            low = tok.lower()
            if low in ("top", "bottom"):
                lay = 1 if low == "bottom" else 0
            elif low == "via":
                cu.vias.append((x, y, p1.net))
            elif "," in tok and tok.replace(",", "").replace(".", "").replace("-", "").isdigit():
                nx, ny = (float(v) for v in tok.split(","))
                cu.segments.append((x, y, nx, ny, lay, width, p1.net)); x, y = nx, ny
            else:
                c2, p2 = route.find_pad(b, tok)
                if p2.net != p1.net:
                    raise SystemExit(f"--path: {tok} is on {b.nets.get(p2.net, '-')}, the path from {text[0]} on {b.nets.get(p1.net, '-')}")
                if p2.side not in ("Both", "Bottom" if lay else "Top"):
                    raise SystemExit(f"--path: the path reaches {tok} on {'bottom' if lay else 'top'}, and {tok} is on {p2.side}")
                cu.segments.append((x, y, p2.x, p2.y, lay, width, p1.net)); x, y = p2.x, p2.y
        n_paths += 1
    out = a.o or a.file
    if not a.o:
        _keep(a.file, "wire")
    kicad.add_copper(a.file, out, cu, drill=a.drill, via=a.via, names=b.nets)
    print(f"  {n_paths} path(s): {len(cu.segments)} run(s), {len(cu.vias)} via(s), laid as told")
    print(out)
    _redraw(out, _load(out))
    for line in drc_report(out)[0]:
        print(line)
    return 0


def _wire_to_net(a, b, r, cl, cu, name: str, net: int, kic: bool) -> int:
    """pcb wire BOARD "PAD NET": the pad to the nearest landing on its net's
    tracks and vias, a T on a track's centre line or a via's centre, the
    next nearest when one will not lay. 1 when refused."""
    import math
    from . import route
    if not kic:
        print(f"  {name} -> {b.nets[net]}: a run to a net's copper is for a KiCad board; name a pad"); return 1
    _c, p1 = route.find_pad(b, name)
    if p1.net != net:
        print(f"  {name} is on {b.nets.get(p1.net, '-')}, not {b.nets[net]}"); return 1
    nc = _NetCopper(b, net, cu.segments)
    if not nc.copper():
        print(f"  {b.nets[net]} has no track or via yet: name a pad, pcb wire {a.file} \"{name} REF.PIN\""); return 1
    want = None
    if a.layer:
        want = 1 if a.layer.lower() in ("b.cu", "bottom", "b") else 0
    lands = [ld for _d, ld in nc.landings(p1, pads=False)
             if want is None or ld.side in ("Both", "Bottom" if want else "Top")]
    if not lands:
        print(f"  {name} -> {b.nets[net]}: no track or via of the net outside the copper {name} already reaches"
              + (f" on {a.layer}" if a.layer else "") + " on a layer it shares"); return 1
    why = []
    for ld in lands[:6]:
        lay = want if want is not None else (1 if "Bottom" in (p1.side, ld.side) else 0)
        path, how = route.wire(cl, p1, ld, (name, ld.on), lay)
        if path is None:
            why.append(f"{ld.on}: {how}"); continue
        mm = sum(math.dist(p, q) for p, q in zip(path, path[1:]))
        print(f"  {name} -> {ld.on} at {ld.x:.2f},{ld.y:.2f} ({b.nets[net]}): {how}, {mm:.2f} mm on {b.layers.get(lay, lay)}")
        cu.segments += [(p[0], p[1], q[0], q[1], lay, r.width, net) for p, q in zip(path, path[1:])]
        for p, q in zip(path, path[1:]):
            cl._claim_seg(lay, *p, *q, r.width + r.clearance, "trace", net=net)
        return 0
    print(f"  {name} -> {b.nets[net]}: " + "; ".join(why))
    print(f"  next: pcb near {a.file} {name} names what is in the way")
    return 1


def near_lines(board: Path) -> list[list[str]]:
    """The circuit file's `near` lines, in file order, each as its pads' names."""
    rules, _fns, said = _bypass_rules(board)
    for line in said:
        print(f"  {line}")
    return [[f"{ref}.{pin}" for ref, pin in rule.refs] for rule in rules if getattr(rule, "verb", "") == "near"]


def _bypass_runs(board: Path, b, lines: list[list[str]], taps: list) -> list[list[str]]:
    """A near line [CAP.PAD, CHIP.PIN] for every pin a `bypass` line names (by number or by name, as
    `_bypass_pins` reads it; bulk caps left out) that no near or tap line joins to that cap: its run to the
    cap's pad on its net, or to copper already laid to that cap. Ground is left out. pcb astar lays them
    after the near lines: the dock's `bypass C22 U7.13 U7.14` with `near U7.13 C22.1` alone left U7.14 to
    astar, who gave it a via of its own once C22 had its rail via (44a360af)."""
    joined = {(n, m.split(".")[0]) for ln in lines for n in ln for m in ln}
    joined |= {(t.pin, t.pad.split(".")[0]) for t in taps}
    out = []
    for cap_pad, pin in _bypass_pairs(board, b):
        if (pin, cap_pad.split(".")[0]) not in joined:
            out.append([cap_pad, pin])
            joined.add((pin, cap_pad.split(".")[0]))
    return out


def _bypass_pairs(board: Path, b) -> list[tuple[str, str]]:
    """(CAP.PAD, CHIP.PIN) for every pin a `bypass` line names (by number or by name, as `_bypass_pins`
    reads it; bulk caps left out) and the cap's pad on that pin's net. Ground is left out."""
    rules, fns, _said = _bypass_rules(board)
    out = []
    for chip in sorted({ref for r in rules if r.verb == "bypass" for ref, _ in r.refs[1:]}):
        U = b.component(chip)
        if U is None:
            continue
        serve, _ = _bypass_pins(chip, rules, fns, {q.number for q in U.pads})
        for cap, pins in serve.items():
            C = b.component(cap)
            for pin in sorted(pins, key=lambda v: (len(v), v)):
                for p in (q for q in U.pads if q.number == pin):
                    cq = next((q for q in (C.pads if C else []) if q.net == p.net and p.net is not None and p.net >= 0), None)
                    if cq is None or route_ground(b.nets.get(p.net, "")):
                        continue
                    out.append((f"{cap}.{cq.number}", f"{chip}.{pin}"))
    return list(dict.fromkeys(out))


def rail_links(board: Path, b):
    """How a near line's pads on one net are read, for pcb wire --near and pcb report: laid(net id) ->
    None when each pad links to the line as written, else the pairs of that net that are laid, as
    frozensets of two pad names. A net with a pour on the board is a rail, as ground is: its pads reach
    the pour by a via each (pcb via), and a near line is placement only for them, but for a bypass pair,
    a cap's pad and the chip pin a `bypass` line gives it, which is laid as the short run it is."""
    poured = {q.net for q in b.pours}
    pairs = None

    def laid(net: int):
        nonlocal pairs
        if net not in poured or route_ground(b.nets.get(net, "")):
            return None
        if pairs is None:
            pairs = {frozenset(pr) for pr in _bypass_pairs(board, b)}
        return pairs
    return laid


def _seg_gap(a, b) -> float:
    """Closest approach of two segments ((x0, y0), (x1, y1)), centre lines."""
    import math
    def pt_seg(p, s0, s1):
        dx, dy = s1[0] - s0[0], s1[1] - s0[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - s0[0]) * dx + (p[1] - s0[1]) * dy) / L2))
        return math.dist(p, (s0[0] + t * dx, s0[1] + t * dy))
    def cross(p, q, r_, s_):
        o = lambda u, v, w: (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
        return o(p, q, r_) * o(p, q, s_) < 0 and o(r_, s_, p) * o(r_, s_, q) < 0
    if cross(*a, *b):
        return 0.0
    return min(pt_seg(a[0], *b), pt_seg(a[1], *b), pt_seg(b[0], *a), pt_seg(b[1], *a))


def _merge_runs(segs: list) -> list:
    """Collinear segments of one net, layer and width that overlap become
    one, their union: three runs off Q5.1 along one line were laid as three
    stacked tracks, and R7.1's run doubled back over U1.29's. A run
    that ends on the merged one stays, a T."""
    import math
    out, pool = [], list(segs)
    while pool:
        x0, y0, x1, y1, lay, w, net = pool.pop()
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        if L < 1e-9:
            continue
        ux, uy = dx / L, dy / L
        lo, hi = 0.0, L
        grew = True
        while grew:
            grew = False
            for k, (a0, b0, a1, b1, l2, w2, n2) in enumerate(pool):
                if (l2, w2, n2) != (lay, w, net):
                    continue
                # both ends on this line?
                off = lambda px, py: abs((px - x0) * uy - (py - y0) * ux)
                if off(a0, b0) > 1e-3 or off(a1, b1) > 1e-3:
                    continue
                t0 = (a0 - x0) * ux + (b0 - y0) * uy
                t1 = (a1 - x0) * ux + (b1 - y0) * uy
                s0, s1 = min(t0, t1), max(t0, t1)
                if s1 < lo - 1e-3 or s0 > hi + 1e-3:
                    continue                    # on the line but apart: two runs, kept two
                lo, hi = min(lo, s0), max(hi, s1)
                pool.pop(k)
                grew = True
                break
        out.append((x0 + lo * ux, y0 + lo * uy, x0 + hi * ux, y0 + hi * uy, lay, w, net))
    return out


def _seg_rect_gap(p, q, pad) -> float:
    """Gap from segment pq's centre line to the pad's copper, its rectangle (or
    circle) in its own frame; 0 when they meet."""
    import math
    c, s_ = math.cos(-pad.angle), math.sin(-pad.angle)
    loc = lambda pt: ((pt[0] - pad.x) * c - (pt[1] - pad.y) * s_, (pt[0] - pad.x) * s_ + (pt[1] - pad.y) * c)
    a, b_ = loc(p), loc(q)
    hw, hh = pad.style.width / 2, pad.style.height / 2
    if pad.style.shape == "Ellipse" and abs(hw - hh) < 1e-6:
        return max(0.0, _seg_gap((a, b_), ((0, 0), (0, 0))) - hw)
    def pt_rect(x, y):
        dx, dy = max(abs(x) - hw, 0), max(abs(y) - hh, 0)
        return math.hypot(dx, dy)
    # closed form (it sampled the segment every 0.02 mm, 36 million calls in one io
    # tuck): the segment meets the box (clipped to it, Liang-Barsky) or the gap is an end to the
    # box or a corner to the segment
    t0, t1, dx_, dy_ = 0.0, 1.0, b_[0] - a[0], b_[1] - a[1]
    for pk, qk in ((-dx_, a[0] + hw), (dx_, hw - a[0]), (-dy_, a[1] + hh), (dy_, hh - a[1])):
        if pk == 0:
            if qk < 0:
                t0, t1 = 1.0, 0.0
                break
        elif pk < 0:
            t0 = max(t0, qk / pk)
        else:
            t1 = min(t1, qk / pk)
    if t0 <= t1:
        return 0.0
    corners = [(sx * hw, sy * hh) for sx in (-1, 1) for sy in (-1, 1)]
    return min([pt_rect(*a), pt_rect(*b_)] + [_seg_gap((a, b_), (cn, cn)) for cn in corners])


def _custom_pads(path: Path, b) -> list[tuple[str, object, list]]:
    """(REF, pad, its polygons in the board frame) for every custom pad: the loaded pad is its anchor
    alone (the dock's U3.15, 1 x 1 mm, a 1.6 x 4.4 mm comb in copper), which a run read as the whole pad
    passed 0.03 mm off."""
    import math
    from lcsc2kicad import sx
    from . import kicad
    by_ref = {c.ref: c for c in b.components}
    out = []
    for fp in (n for n in kicad._doc(Path(path)) if isinstance(n, list) and n and n[0] == "footprint"):
        ref = next((str(q[2]) for q in fp if isinstance(q, list) and q[:2] == ["property", "Reference"]), None)
        c = by_ref.get(ref)
        for j, p in enumerate(q for q in fp if isinstance(q, list) and q and q[0] == "pad"):
            if c is None or len(p) < 4 or str(p[3]) != "custom" or j >= len(c.pads):
                continue
            pad = c.pads[j]
            ca, sa = math.cos(pad.angle), math.sin(pad.angle)
            polys = []
            for g in sx.find(sx.get(p, "primitives") or [], "gr_poly"):
                pts = [(float(v[1]), -float(v[2])) for v in sx.find(sx.get(g, "pts") or [], "xy")]
                polys.append([(pad.x + u * ca - v * sa, pad.y + u * sa + v * ca) for u, v in pts])
            if polys:
                out.append((ref, pad, polys))
    return out


def _seg_poly_gap(p, q, poly) -> float:
    """Gap from segment pq's centre line to a filled polygon's edge, 0 when the segment enters it."""
    def inside(pt):
        x, y, hit = pt[0], pt[1], False
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
        return hit
    if inside(p) or inside(q):
        return 0.0
    return min(_seg_gap((p, q), e) for e in zip(poly, poly[1:] + poly[:1]))


def _seg_pad_copper_gap(p, q, pad) -> float:
    """Gap from segment pq's centre line to the pad's copper with its corners round, 0 when the
    line enters it: an oval pad is a stadium, a rectangle has KiCad's default roundrect corners
    (a quarter of its short side), a circle is a circle. What `_NetCopper` joins a track to a pad
    by, mid-span: read as square corners, a track passing 0.3 mm off J1.13's oval end joined it
    (ch32)."""
    import math
    c, s_ = math.cos(-pad.angle), math.sin(-pad.angle)
    loc = lambda pt: ((pt[0] - pad.x) * c - (pt[1] - pad.y) * s_, (pt[0] - pad.x) * s_ + (pt[1] - pad.y) * c)
    (ax, ay), (bx, by) = loc(p), loc(q)
    hw, hh = pad.style.width / 2, (pad.style.height or pad.style.width) / 2
    r = min(hw, hh) * (1.0 if pad.style.shape in ("Obround", "Ellipse") else 0.5)
    cw, ch = hw - r, hh - r                                  # the core box; the copper is it grown by r
    # Liang-Barsky: does the segment enter the core box?
    t0, t1, dx, dy = 0.0, 1.0, bx - ax, by - ay
    for pp, qq in ((-dx, ax + cw), (dx, cw - ax), (-dy, ay + ch), (dy, ch - ay)):
        if abs(pp) < 1e-12:
            if qq < 0:
                break
        else:
            t = qq / pp
            if pp < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    else:
        if t0 <= t1:
            return 0.0
    box = lambda x, y: math.hypot(max(abs(x) - cw, 0.0), max(abs(y) - ch, 0.0))
    corners = [(sx * cw, sy * ch) for sx in (-1, 1) for sy in (-1, 1)]
    d = min([box(ax, ay), box(bx, by)] + [_seg_gap(((ax, ay), (bx, by)), (k, k)) for k in corners])
    return max(0.0, d - r)


def _dru_clearances(board: Path) -> dict[str, float]:
    """REF -> clearance from the .kicad_dru beside the board: rules of the
    form memberOfFootprint('REF') with a clearance min (U1's 0.15 escape)."""
    import re
    dru = board.with_suffix(".kicad_dru")
    out = {}
    if dru.exists():
        for block in re.split(r"\n\(rule ", dru.read_text()):
            m = re.search(r"constraint clearance \(min ([0-9.]+)mm\)", block)
            if m:
                for ref in re.findall(r"memberOfFootprint\('([^']+)'\)", block):
                    out[ref] = float(m.group(1))
    return out


class _Find(dict):
    """Union-find over pad names; calling it finds a name's root."""
    def __call__(self, x):
        self.setdefault(x, x)
        while self[x] != x:
            self[x] = self[self[x]]
            x = self[x]
        return x

    def union(self, x, y):
        self[self(x)] = self(y)


def route_ground(name: str) -> bool:
    from .tuck import is_ground
    return is_ground(name)


def _octo(ax, ay, bx, by) -> float:
    """The length of the shortest run at 0, 45 and 90 degrees between two points."""
    dx, dy = abs(ax - bx), abs(ay - by)
    return max(dx, dy) + (2 ** 0.5 - 1) * min(dx, dy)


class _NetCopper:
    """A net's copper as groups of what is already joined, and every landing
    each group offers a run (pcb wire): its pads, a point on
    each track's centre line, its vias. Tracks are the board's and `extra`
    (ax ay bx by layer width net). Joined as KiCad joins them: a track
    ending inside a pad or a via, or inside another track's copper on its
    layer (a client board's TAIL_FEED strip is two tracks overlapping, not
    meeting end to end, and read as two it drew an 8 mm run between them). Inner-layer tracks join groups but offer no landing: --near and
    --easy lay on the outer layers. `more`: vias not on the board yet
    (x y net diameter), a through link's laid in this pass."""

    CELL = 2.0          # mm, the cells its copper is sorted into to find what is near what

    def __init__(self, b, net: int, extra: list, more=()):
        import math
        self.b, self.net, self.half = b, net, []
        self.pads = [(f"{c.ref}.{p.number}", p) for c in b.components for p in c.pads if p.net == net]
        self.segs, vias = [], {}
        for t in b.traces:
            if t.net != net:
                continue
            for (ax, ay, lay, w, st), (bx, by, *_) in zip(t.points, t.points[1:]):
                if math.dist((ax, ay), (bx, by)) < 1e-6:
                    # a KiCad via comes in as a zero-length trace per layer, as wide as the via
                    vias.setdefault((round(ax, 4), round(ay, 4)), (ax, ay, w / 2))
                else:
                    self.segs.append(((ax, ay), (bx, by), lay))
                    self.half.append(w / 2)
        for x0, y0, x1, y1, l, w, n in extra:
            if n == net:
                self.segs.append(((x0, y0), (x1, y1), l)); self.half.append(w / 2)
        for x, y, n, dia, *_ in more:
            if n == net:
                vias.setdefault((round(x, 4), round(y, 4)), (x, y, dia / 2))
        self.vias = [(x, y) for x, y, _r in vias.values()]
        via_r = [r_ for _x, _y, r_ in vias.values()]
        find = self.find = _Find()
        for n, _p in self.pads:
            find(n)

        def on(pt, s, r=0.01):
            (ax, ay), (bx, by) = s
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0 if L2 == 0 else max(0, min(1, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
            return math.dist(pt, (ax + t * dx, ay + t * dy)) <= max(r, 0.01)

        def pad_on(p, lay):
            return p.side == "Both" or (p.side == "Top") == (lay == 0)

        # what can touch what, by 2 mm cells: each track's box grown by its half width, each pad's by
        # its longer half side, each via's by its radius. Every pair the tests below join has boxes that
        # meet, so the groups are the ones every pair tested would give; a ground net of 600 vias and
        # 1 500 tracks is a million pairs one against the other and a few thousand that are near
        size = self.CELL

        def cells_of(x0, y0, x1, y1):
            return [(i, j) for i in range(int(x0 // size), int(x1 // size) + 1) for j in range(int(y0 // size), int(y1 // size) + 1)]

        def seg_cells(k):
            (ax, ay), (bx, by), _l = self.segs[k]
            g = max(self.half[k], 0.01) + 0.01
            return cells_of(min(ax, bx) - g, min(ay, by) - g, max(ax, bx) + g, max(ay, by) + g)
        pad_at: dict = {}
        for i, (_n, p) in enumerate(self.pads):
            g = max(p.style.width, p.style.height) / 2 + 0.01
            for c in cells_of(p.x - g, p.y - g, p.x + g, p.y + g):
                pad_at.setdefault(c, []).append(i)
        seg_at: dict = {}
        near_pads = lambda cs: sorted({i for c in cs for i in pad_at.get(c, ())})
        near_segs = lambda cs: sorted({m for c in cs for m in seg_at.get(c, ())})

        for k, (s0, s1, lay) in enumerate(self.segs):
            find(("s", k))
            here = seg_cells(k)
            for n, p in (self.pads[i] for i in near_pads(here)):
                if not pad_on(p, lay):
                    continue
                r = min(p.style.width, p.style.height) / 2
                if any(math.dist(e, (p.x, p.y)) <= r for e in (s0, s1)):
                    find.union(("s", k), n)
                    continue
                # a track whose copper runs over the pad mid-span joins it too, as KiCad's connectivity
                # does: ldo's EN track through C4.1's centre and summer's SUM track over R1.2 read
                # as opens to the look, which drew ratlines over joined copper
                reach = max(p.style.width, p.style.height) / 2 + self.half[k]
                if _seg_gap((s0, s1), ((p.x, p.y), (p.x, p.y))) <= reach and _seg_pad_copper_gap(s0, s1, p) < self.half[k]:
                    find.union(("s", k), n)
            for m in near_segs(here):                    # (the tracks before this one: the later ones are not in yet)
                o0, o1, l2 = self.segs[m]
                if l2 == lay and (any(on(e, (o0, o1), self.half[m]) for e in (s0, s1))
                                  or any(on(e, (s0, s1), self.half[k]) for e in (o0, o1))):
                    find.union(("s", k), ("s", m))
            for c in here:
                seg_at.setdefault(c, []).append(k)
        for k, (x, y) in enumerate(self.vias):
            find(("v", k))
            here = cells_of(x - via_r[k] - 0.01, y - via_r[k] - 0.01, x + via_r[k] + 0.01, y + via_r[k] + 0.01)
            for m in near_segs(here):
                s0, s1, _l = self.segs[m]
                # copper touching copper, as KiCad joins them: a track end inside the via's ring plus
                # the track's half width, or a track running over the via (faders-b: CHORUS_RATE's
                # F.Cu end 0.41 mm off a 0.81 mm via, KEY_KS0's track 0.34 mm past a via's centre --
                # KiCad counted both joined, the look drew ratlines and the copper gate read opens)
                if on((x, y), (s0, s1), via_r[k] + self.half[m]):
                    find.union(("v", k), ("s", m))
            for n, p in (self.pads[i] for i in near_pads(here)):
                if math.dist((x, y), (p.x, p.y)) <= min(p.style.width, p.style.height) / 2:
                    find.union(("v", k), n)

    def copper(self) -> bool:
        """Whether the net has any track or via yet."""
        return bool(self.segs or self.vias)

    def landings(self, src, roots=None, pads=True):
        """(run length at 0/45/90, Landing) for every landing pad `src` may
        end a run on: in a group other than its own (only `roots`' groups
        when given), on a layer it shares. On a track: the foot of the
        perpendicular from src to the centre line, clamped inside the
        track, and where each 45-degree leg from src meets it."""
        import math
        from .route import Landing
        find, own = self.find, None
        for n, p in self.pads:
            if p is src:
                own = find(n)
        ok = lambda key: find(key) != own and (roots is None or find(key) in roots)
        reach = lambda side: src.side == "Both" or side == "Both" or side == src.side
        out = []
        if pads:
            for n, p in self.pads:
                if p is not src and ok(n) and reach(p.side):
                    out.append(Landing(p.x, p.y, p.side, self.net, n, "pad", n))
        lname = lambda l: self.b.layers.get(l, l)
        for k, ((ax, ay), (bx, by), lay) in enumerate(self.segs):
            side = {0: "Top", 1: "Bottom"}.get(lay)
            if side is None or not ok(("s", k)) or not reach(side):
                continue
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            if L2 < 1e-12:                                  # a zero-length piece (put splits a T at its end): its point is a via's or a pad's
                continue
            t = max(0.0, min(1.0, ((src.x - ax) * dx + (src.y - ay) * dy) / L2))
            pts = [(ax + t * dx, ay + t * dy)]
            for ux, uy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                det = dx * uy - ux * dy                     # src + s*u = a + t*d
                if abs(det) < 1e-9:
                    continue
                s_ = (dx * (ay - src.y) - dy * (ax - src.x)) / det
                t_ = (ux * (ay - src.y) - uy * (ax - src.x)) / det
                if s_ > 1e-6 and 0.0 <= t_ <= 1.0:
                    pts.append((ax + t_ * dx, ay + t_ * dy))
            on = f"track {ax:.2f},{ay:.2f}-{bx:.2f},{by:.2f} {lname(lay)}"
            seen = set()
            for x, y in pts:
                if (round(x, 3), round(y, 3)) not in seen:
                    seen.add((round(x, 3), round(y, 3)))
                    out.append(Landing(x, y, side, self.net, ("s", k), "track", on))
        for k, (x, y) in enumerate(self.vias):
            if ok(("v", k)):
                out.append(Landing(x, y, "Both", self.net, ("v", k), "via", f"via {x:.2f},{y:.2f}"))
        # a tie goes to a pad, then a via: a track's end on a via is the via
        rank = {"pad": 0, "via": 1, "track": 2}
        return sorted(((_octo(src.x, src.y, l.x, l.y), l) for l in out), key=lambda e: (round(e[0], 6), rank[e[1].kind]))


_NEAR_CLAIM_ALL = False        # a test's switch: every run of the pass claimed into every pair's window, as before 12/20


def _wire_near(a) -> int:
    """pcb wire --near: each `near` line's pads joined on the top, in file
    order, the hand router's low-hanging fruit before any via or pour
    (a GND via laid first sent a client board's SW node round
    the board). A line is wired as tuck placed it, a chain: each pad, in the
    line's order, to its nearest partner already down on the line, pad edge
    to pad edge (tuck.nearest_down, the near pass's own pairing
    night). A pair that will not lay is a placement finding, named with
    what is in the way, never a farther pair (hard routing is
    placement): --gate exits 1 on it. Shapes only, straight, an L or one
    45, the shortest that lays, never a search, and no run past 1.5x its
    straight gap. A pair with a pad on each side of the board is laid
    through it (easy.through): one via beside one of the two pads and a run
    from each pad to it on that pad's side, the link of least copper that
    lays, no more than 1.5x its gap, which is the least copper that link
    could be were the two pads alone on the board; the via is held to what
    `pcb via BOARD NET --at` holds one (freevia.Judge) and off every run and
    via laid before it in the pass. Each run is checked
    against every run laid before it exactly, centre lines and widths, since
    the claim grid cannot see a track inside a fine-pitch pad's grown cells.
    Each run is its net's class width from the .kicad_pro (the
    circuit file's class lines are the only source of widths). Ground is
    pours and vias, never track: a line led by a ground pad is placement
    intent only. A net with a pour on the board is a rail, as ground is
    (rail_links): its pads reach the pour by a via each, and of a near
    line only its bypass pair, a cap's pad and the pin a `bypass` line
    gives it, is laid. A pad its line's copper already reaches (a block stamped
    with its saved layout arrives wired) is joined, not laid again. A run
    ends on a landing of the copper it joins: a pad, a via's
    centre, or a T on a track's centre line, never the track's edge, so a
    later width change cannot open the joint. A run is never narrower than
    Board Setup's minimum track width, nor nearer the board edge than its
    copper-to-edge clearance: KiCad's DRC holds both, whatever the class says.

    pcb astar calls this before its route, and pcb report for its rule 8
    (astar.near_runs: one pass, one list), with six more fields: `nets` and
    `except_nets` (globs: only those nets' near and tap runs, or all but),
    `among` (REF.PIN ...: of those nets only the runs with an end among these pads. A tap with neither
    end among them is not laid and not fenced: it is on a net the caller keeps, which the router does
    not wire; no run of the pass may touch its pin), `kept` (a pair whose pads both carry copper already is left as it is, and
    a run only the board's own copper blocks is the router's: on a routed
    board that copper stays, so a small change still routes), `quiet` (no
    picture, no DRC: astar's own follows) and `collect` (every run not laid
    comes back in `a.left`, a dict each: pad, mate, net, why; twin pins on
    one part are the router's and not among them). A refused pair's why
    names the pads in the way, each reason a shape clear of the pads was
    passed over (a run laid before it in this pass, the edge, a tapped pin)
    and the other nets' copper that lies across the straight line between
    the two pads (the claim grid says only `trace`)."""
    import fnmatch
    import math
    from . import kicad, near as N_, power, route, taps as T, tuck as TK
    globs = lambda s: [g.strip() for g in (s or "").split(",") if g.strip()]
    only_nets, but_nets = globs(getattr(a, "nets", None)), globs(getattr(a, "except_nets", None))
    among = getattr(a, "among", None)          # REF.PIN ...: only the runs with an end among them are laid (pcb reroute)

    def wanted(name: str) -> bool:
        # astar's --nets / --except: only those nets' runs are laid and gated
        hit = lambda gs: any(fnmatch.fnmatchcase(name, g) for g in gs)
        return (not only_nets or hit(only_nets)) and not hit(but_nets)
    lines = near_lines(a.file)
    tap_list, _said = T.read(a.file)
    if not lines and not tap_list and not a.easy and not getattr(a, "bypass_only", False) and not getattr(a, "taps_only", False):
        # the gate's refusal, said as what it is: a
        # circuit-file finding, not a part standing in the way
        circ = circuit_file(Path(a.file))
        raise SystemExit(f"placement: no `near` or `tap` lines in {circ.name if circ else 'the circuit file'} for this board. "
                         "The fix is in the circuit file, not on the board: a `near REF.PIN REF.PIN ...` line for each "
                         "arrangement that matters (the hot loop, a feedback node, a cap at its pin) and a `tap PIN PAD` "
                         "line for a pin fed through one run; ~/tools/pcb/docs/sections.md, What the lines say")
    # --skip: parts, or blocks from build/pcb/blocks.json, left alone for hand work, nothing else.
    # A fine-pitch part is not skipped: its pcb fanout runs first and these runs land on it
    skip: set[str] = set()
    if a.skip:
        import json
        bf = _work(a.file) / "blocks.json"
        blocks = json.loads(bf.read_text()).get("blocks", {}) if bf.exists() else {}
        for tok in (t.strip() for t in a.skip.split(",")):
            if tok:
                skip |= set(blocks[tok]) if tok in blocks else {tok}
        print(f"  skipped, left alone: {' '.join(sorted(skip))}")
    if a.only:
        # --only: the complement of --skip, so a fix after settle lays the moved parts' gaps and nothing else:
        # a pad the plane reaches reads as a gap here, and --easy alone would track it (control board R24)
        import json
        bf = _work(a.file) / "blocks.json"
        blocks = json.loads(bf.read_text()).get("blocks", {}) if bf.exists() else {}
        keep_only = set()
        for tok in (t.strip() for t in a.only.split(",")):
            if tok:
                keep_only |= set(blocks[tok]) if tok in blocks else {tok}
        skip |= {c.ref for c in _load(a.file).components} - keep_only
        print(f"  only: {' '.join(sorted(keep_only))}")
    if not a.o:
        _keep(a.file, "wire")
    b = _load(a.file)
    r0 = kicad.rules(a.file)
    r = type(r0)(r0.width, a.clearance or r0.clearance, r0.notes)
    for n in r.notes:
        print(f"  {n}")
    classes = kicad.NetClasses(a.file)
    # each net's class clearance: a run keeps the larger of its own and its neighbour's (hbridge's MOTOR 0.3)
    # (a classed net only: the Default class is the board's clearance, which a footprint's .kicad_dru rule may lower)
    net_clear = {i: float((classes.classes.get(classes.of(n)) or {}).get("clearance") or 0.0) for i, n in b.nets.items()
                 if n and classes.of(n) != "Default"}
    pads_on = {0: [], 1: []}
    for c in b.components:
        for pad in c.pads:
            if not pad.copper:
                continue      # a paste window has no copper to keep off (yakbak U5's EP windows refused its taps, 11/15)
            for l in ((0, 1) if pad.side == "Both" else ((0,) if pad.side == "Top" else (1,))):
                pads_on[l].append((c.ref, pad))
    pad_rule = _dru_clearances(a.file)
    floor = kicad.min_track_width(a.file) or 0.0          # the dock's Default 6 mil under its 7 mil floor
    edge = kicad.edge_clearance(a.file) or 0.0
    rim = [(x, y) for x, y, _ in (b.outline or [])]
    rim = list(zip(rim, rim[1:] + rim[:1])) if edge > 0 and len(rim) > 2 else []
    customs = [e for e in _custom_pads(a.file, b) if e[1].copper]
    cu = power.Copper()
    grids: dict[float, route.Claims] = {}
    through_vias: list = []                    # (x, y, net, diameter, drill): each through link's via, laid in this pass

    def claim_via(g, g_wd, x, y, net, dia):
        # a via is copper on every layer
        for l in g.cells:
            g._claim_seg(l, x, y, x, y, dia / 2 + r.clearance + g_wd / 2, "trace", net=net)

    def grid(wd):
        # the claim grid is grown for one width: each width its own, with every run laid so far in it
        if wd not in grids:
            g = route.Claims(b, type(r)(wd, r.clearance, r.notes))
            for x0, y0, x1, y1, l, sw, n in cu.segments:
                g._claim_seg(l, x0, y0, x1, y1, sw / 2 + r.clearance + wd / 2, "trace", net=n)
            for x, y, n, dia, _dr in through_vias:
                claim_via(g, wd, x, y, n, dia)
            grids[wd] = g
        return grids[wd]

    # the tapped pins and their runs: nothing else of their net may touch them
    guarded: dict[str, tuple] = {}             # pin -> (its pad, its run's lanes, the tap)

    def vetoed(path, widths, lay, p1, me):
        # a shape the claim grid leaves clear that still may not lay: it touches a tapped pin or a tap
        # run of its own net (the grid lets a net touch its own copper), or crowds another net's run
        # laid before it (the grid's cells are coarser than the clearance). Read twice: by easy.fit,
        # each shape in turn, so the next shortest is tried; and after it, on a searched path
        for (p, q), wd_ in zip(zip(path, path[1:]), widths):
            # the claim grid holds the edge off by the clearance only; KiCad holds it off by copper-to-edge
            if any(_seg_gap((p, q), e) < wd_ / 2 + edge - 1e-4 for e in rim):
                return f"within {U.mil(edge)} of the board edge"
            for ref, pad, polys in customs:
                if pad.net == p1.net or not (pad.side == "Both" or (pad.side == "Bottom") == (lay == 1)):
                    continue
                need = wd_ / 2 + max(pad_rule.get(ref, r.clearance), net_clear.get(pad.net, 0.0), net_clear.get(p1.net, 0.0))
                if min(_seg_poly_gap(p, q, pg) for pg in polys) < need - 1e-4:
                    return f"within the clearance of {ref}.{pad.number}"
            for pin, (pp, runs, _t) in guarded.items():
                if pp.net != p1.net or pin == me:
                    continue
                if (pp.side == "Both" or (pp.side == "Bottom") == (lay == 1)) and _seg_rect_gap(p, q, pp) < wd_ / 2 + r.clearance - 1e-4:
                    return f"touches the tapped pin {pin}"
                if pin in sharing:
                    continue                # a tap to the same pad: its run is this run's to land on
                for ra, rz, rl, rw in runs:
                    if rl == lay and _seg_gap((p, q), (ra, rz)) < (wd_ + rw) / 2 + r.clearance - 1e-4:
                        return f"touches {pin}'s tap run"
            for x0, y0, x1, y1, l, sw, net in cu.segments:
                cl_ = max(r.clearance, net_clear.get(net, 0.0), net_clear.get(p1.net, 0.0))
                if l == lay and net != p1.net and _seg_gap((p, q), ((x0, y0), (x1, y1))) < (wd_ + sw) / 2 + cl_:
                    return f"crosses or crowds the {b.nets.get(net, net)} run laid before it"
            for x, y, net, dia, _dr in through_vias:
                cl_ = max(r.clearance, net_clear.get(net, 0.0), net_clear.get(p1.net, 0.0))
                if net != p1.net and _seg_gap((p, q), ((x, y), (x, y))) < (wd_ + dia) / 2 + cl_:
                    return f"crosses or crowds the {b.nets.get(net, net)} via laid before it"
        return None

    def over_line(p1, p2, lay) -> list[str]:
        # the other nets' copper on `lay` the straight line from p1 to p2 crosses: this pass's runs, then the board's own
        line = ((p1.x, p1.y), (p2.x, p2.y))
        out = []
        for x0, y0, x1, y1, l, sw, net in cu.segments:
            if l == lay and net != p1.net and _seg_gap(line, ((x0, y0), (x1, y1))) < sw / 2:
                out.append(f"the {b.nets.get(net, net)} run laid before it")
        for t in b.traces:
            if t.net == p1.net:
                continue
            for (ax, ay, l, w, _s), (bx, by, *_) in zip(t.points, t.points[1:]):
                if l == lay and (ax, ay) != (bx, by) and _seg_gap(line, ((ax, ay), (bx, by))) < w / 2:
                    out.append(f"{b.nets.get(t.net, t.net)}'s track on the board")
        return list(dict.fromkeys(out))

    bare: dict[float, route.Claims] = {}

    def bare_grid(wd):
        # the claim grid with none of the board's own tracks and vias, only this pass's runs: is it them in the way?
        if wd not in bare:
            import copy as _copy
            b_ = _copy.copy(b)
            b_.traces = []
            g = route.Claims(b_, type(r)(wd, r.clearance, r.notes))
            for x0, y0, x1, y1, l, sw, n in cu.segments:
                g._claim_seg(l, x0, y0, x1, y1, sw / 2 + r.clearance + wd / 2, "trace", net=n)
            for x, y, n, dia, _dr in through_vias:
                claim_via(g, wd, x, y, n, dia)
            bare[wd] = g
        return bare[wd]

    def lay_pair(n1, p1, n2, p2, search=False, stretch=1.5, me=None, rows=None, dry=False):
        # `rows`: (easy.Rows, is_open) -- a run that walls in another net's open pins is refused (faders-b U4)
        # p1 a pad, p2 a pad or a route.Landing on p1's net's copper; `me` the tapped pin a tap run leaves.
        # `dry`: only whether it would lay with the board's own copper gone, nothing laid
        if (n1 in guarded and n1 != me) or n2 in guarded:
            return None, f"{n1 if n1 in guarded else n2} is tapped: its only copper is its tap run"
        lay = 1 if p1.side == "Bottom" or p2.side == "Bottom" else 0
        wd = max(classes.width(b.nets.get(p1.net, "")), floor)
        if not search:
            # easy's test, the one tuck places by and the report reads (easy.fit); since easy.fit takes
            # the shortest shape a shape refused here passes to the next, as the first
            # clear L did before: T3 -> T2 in test_taps ran its 45 along T1's tap run and stopped
            from . import easy as E
            said: list[str] = []                   # why each shape the grid and the pads left clear was passed over

            def veto(path):
                ws = list(getattr(path, "widths", None) or [wd] * (len(path) - 1))
                why_ = vetoed(path, ws, lay, p1, me)
                if not why_ and rows is not None and me is not None:
                    # a tap run: a shape that walls in another net's open pins passes to the next shape
                    why_ = rows[0].cuts([(p, q, w_) for (p, q), w_ in zip(zip(path, path[1:]), ws)], lay, p1.net, rows[1])
                if why_ and why_ not in said:
                    said.append(why_)
                return why_
            path, how = on_grid(dry, wd, p1, p2, stretch, lambda g: E.fit(g, pads_on[lay], p1, n1, p2, n2, lay, wd, r.clearance, pad_rule,
                                                                         stretch, net_clear, veto=veto))
            if path is None:
                # what stood in the way, whole: the refusal names the pads; the runs laid before it in this pass
                # are the vetoes and the grid's `trace` (the interface's L2.1 -> U4.1 read "blocked by L2.2, U4.5"
                # when RAILS_SW1's run, laid first, lay across every shape the pads left clear)
                how += "".join(f"; a shape the pads leave clear {w}" for w in said if w not in how)
                over = [o for o in over_line(p1, p2, lay) if o not in how]
                if over:
                    how += f"; across the straight line between them: {', '.join(over)}"
                return None, how
            how = ", ".join([how.split(", ")[0]] + [x for x in how.split(", ") if x.startswith("necked")])
        else:
            path, how = on_grid(dry, wd, p1, p2, stretch, lambda g: route.wire(g, p1, p2, (n1, n2), lay, search=search))
            if path is None:
                return None, how
        run = sum(math.dist(p, q) for p, q in zip(path, path[1:]))
        gap = math.dist((p1.x, p1.y), (p2.x, p2.y))
        if run > stretch * gap + 0.2:
            return None, f"a {run:.2f} mm run for a {gap:.2f} mm gap"
        widths = list(getattr(path, "widths", None) or [wd] * (len(path) - 1))
        why_not = vetoed(path, widths, lay, p1, me)
        if why_not:
            return None, why_not
        for (p, q), wd_ in zip(zip(path, path[1:]), widths):
            # every other net's pad, exactly, in the pad's own frame: the claim grid is a cell coarser
            # than the clearance, and three 0.4 mm runs came 0.01 mm inside it at U1 and D7
            for ref, pad in pads_on[lay]:
                if pad.net == p1.net:
                    continue
                need = wd_ / 2 + max(pad_rule.get(ref, r.clearance), net_clear.get(pad.net, 0.0), net_clear.get(p1.net, 0.0))
                if _seg_rect_gap(p, q, pad) < need - 1e-4:
                    return None, f"within the clearance of {ref}.{pad.number}"
        if rows is not None:
            # every other net's open pin keeps its way out: a run along a pin row seals the row
            why_walled = rows[0].cuts([(p, q, wd_) for (p, q), wd_ in zip(zip(path, path[1:]), widths)],
                                      lay, p1.net, rows[1])
            if why_walled:
                return None, why_walled
        if dry:
            return path, how
        segs = [(p[0], p[1], q[0], q[1], lay, wd_, p1.net) for (p, q), wd_ in zip(zip(path, path[1:]), widths)]
        cu.segments += segs
        for g_wd, g in grids.items():
            for x0, y0, x1, y1, _l, sw, _n in segs:
                g._claim_seg(lay, x0, y0, x1, y1, sw / 2 + r.clearance + g_wd / 2, "trace", net=p1.net)
        return path, f"{how}, {run:.2f} mm, {U.mil(wd)}"

    def on_grid(dry, wd, p1, p2, stretch, attempt):
        # attempt(claims) for one pair, on the claims of a window round its two pads. The window's claims
        # read as the whole board's do inside it; an attempt that reads a cell outside it is made again on
        # a window twice as far out, and after four on the whole board's
        gap = math.dist((p1.x, p1.y), (p2.x, p2.y))
        m = (stretch - 1) * gap / 2 + 2.0
        b_ = b
        if dry:
            import copy as _copy
            b_ = _copy.copy(b)
            b_.traces = []
        for _try in range(4):
            box = (min(p1.x, p2.x) - m, min(p1.y, p2.y) - m, max(p1.x, p2.x) + m, max(p1.y, p2.y) + m)
            g = route.Claims(b_, type(r)(wd, r.clearance, r.notes), box=box)
            # only the copper of the pass that reaches the window: every run laid so far was claimed into
            # every pair's window, a board's worth of claims a pair (the interface, 12/20: 37 of the 62 s
            # of 76 pairs were _claim_seg, 114 a pair)
            for x0, y0, x1, y1, l, sw, n in cu.segments:
                reach = sw / 2 + r.clearance + wd / 2
                if not _NEAR_CLAIM_ALL and (max(x0, x1) + reach + 1.0 < box[0] or min(x0, x1) - reach - 1.0 > box[2]
                                            or max(y0, y1) + reach + 1.0 < box[1] or min(y0, y1) - reach - 1.0 > box[3]):
                    continue
                g._claim_seg(l, x0, y0, x1, y1, reach, "trace", net=n)
            for x, y, n, dia, _dr in through_vias:
                if _NEAR_CLAIM_ALL or (box[0] - dia - 2.0 <= x <= box[2] + dia + 2.0 and box[1] - dia - 2.0 <= y <= box[3] + dia + 2.0):
                    claim_via(g, wd, x, y, n, dia)
            try:
                return attempt(g)
            except route.OutsideWindow:
                m *= 2                         # the attempt read past the window: a wider one
        return attempt((bare_grid if dry else grid)(wd))

    judges: dict = {}
    class_clear = {b.nets[i]: c for i, c in net_clear.items() if c}

    def lay_through(n1, p1, n2, p2, dry=False, me=None, rows=None):
        # a pad on each side: one via beside one of them and a run from each pad to it on its own side
        # (easy.through), the via held to what `pcb via BOARD NET --at` holds one (freevia.Judge), and off
        # every run and via laid in this pass. `dry`: as lay_pair's; `me`: the tapped pin a tap run leaves;
        # `rows`: as lay_pair's, held by each run and by the via on both sides
        from . import easy as E, freevia
        if (n1 in guarded and n1 != me) or n2 in guarded:
            return None, f"{n1 if n1 in guarded else n2} is tapped: its only copper is its tap run"
        name = b.nets.get(p1.net, "")
        wd = max(classes.width(name), floor)
        via, drill = classes.via(name)
        key = (name, dry)
        if key not in judges:
            b_ = b
            if dry:
                import copy as _copy
                b_ = _copy.copy(b)
                b_.traces, b_.via_holes = [], []
            judges[key] = freevia.Judge(b_, name, via, drill, r.clearance, class_clear, edge)
        J = judges[key]

        def walled(path, widths, lay):
            stop = vetoed(path, widths, lay, p1, me)
            if not stop and rows is not None:
                stop = rows[0].cuts([(p, q, w_) for (p, q), w_ in zip(zip(path, path[1:]), widths)], lay, p1.net, rows[1])
            return stop
        local = J.beside((p1, p2), N_.OWN_PAD + E.VIA_REACH + via / 2)

        def via_why(x, y):
            stop = local.why(x, y)
            if stop:
                return stop
            for lay in (0, 1):
                stop = vetoed([(x, y), (x, y)], [via], lay, p1, me)
                if not stop and rows is not None:
                    stop = rows[0].cuts([((x, y), (x, y), via)], lay, p1.net, rows[1])
                if stop:
                    return stop
            for vx, vy, _n, _dia, dr in through_vias:
                if math.dist((x, y), (vx, vy)) - (drill + dr) / 2 < J.hole_gap - 1e-4:
                    return f"the hole of the via laid before it at {vx:.2f},{vy:.2f}"
            return None
        link, how = on_grid(dry, wd, p1, p2, 1.5, lambda g: E.through(
            g, pads_on, p1, n1, p2, n2, wd, via, r.clearance, pad_rule, 1.5, net_clear,
            veto=lambda path, lay: walled(path, list(getattr(path, "widths", None) or [wd] * (len(path) - 1)), lay),
            via_why=via_why))
        if link is None or dry:
            return link, how
        segs = [(p[0], p[1], q[0], q[1], lay, wd_, p1.net) for lay, path in link.legs
                for (p, q), wd_ in zip(zip(path, path[1:]), list(getattr(path, "widths", None) or [wd] * (len(path) - 1)))]
        cu.segments += segs
        through_vias.append((*link.via, p1.net, via, drill))
        for g_wd, g in grids.items():
            for x0, y0, x1, y1, l, sw, _n in segs:
                g._claim_seg(l, x0, y0, x1, y1, sw / 2 + r.clearance + g_wd / 2, "trace", net=p1.net)
            claim_via(g, g_wd, *link.via, p1.net, via)
        return link, how

    rail_of = rail_links(a.file, b)
    laid = left = 0
    near_left: list = []                       # (pad, net, why, mate): a near or tap run no straight, L or 45 laid
    kept_left: list = []                       # the same, for a run only the board's own copper blocks (`kept`): the router's
    pour_keep: set[str] = set()                # ground taps: the pour kept off the pin and its run for good
    todo, unlaid = [], set()                   # unlaid: tapped pins no landing here, and no fence for the router
    unfenced: set[str] = set()                 # with `among`: the tapped pins outside it
    tap_laid: list[str] = []                   # the tapped pins whose run is on the board after this pass
    tap_left: dict[str, str] = {}              # the tapped pins whose run would not lie, and why (`collect`: a.tap_laid, a.tap_left)
    how_two: dict[str, str] = {}               # a two-sided tap that did not lay through the board: why
    sharing: set[str] = set()                  # while a tap is laid: the pins tapped at its pad whose run is laid (`vetoed`)
    for t in tap_list:
        try:
            P, Q = route.find_pad(b, t.pin)[1], route.find_pad(b, t.pad)[1]
        except SystemExit as e:
            print(f"  {t.said}: {e}")
            continue
        if P.net != Q.net:
            print(f"  {t.said}: {t.pin} and {t.pad} are on different nets on this board; not laid")
            continue
        if not wanted(b.nets.get(P.net, "")):
            continue
        mine = among is None or t.pin in among or t.pad in among
        if not mine and route_ground(b.nets.get(P.net, "")):
            continue                           # a ground tap that is not this pass's: ground is never laid as a run here
        have = T.pin_copper(b, P.net, t.pin, t.pad, cu.segments, through_vias, T.shared(tap_list, t))
        if t.pin.split(".")[0] in skip or t.pad.split(".")[0] in skip:
            print(f"  {t.said}: skipped, left alone; the grade checks it")
        elif have["segs"] or have["vias"]:
            if have["pads"] or not have["reaches"]:
                print(f"  {t.said}: {t.pin} already has copper other than a run from {t.pad}; left, the grade names it")
                continue
            print(f"  {t.said}: {t.pin} already a run from {t.pad}")
            tap_laid.append(t.pin)
        elif mine:
            todo.append((math.dist((P.x, P.y), (Q.x, Q.y)), t, P, Q))
        guarded[t.pin] = (P, T.lanes(b, t, have), t)         # a pin not laid yet is no landing either
        if not mine:
            unfenced.add(t.pin)                # no run of this pass touches it (guarded); the router gets no fence for it
        elif route_ground(b.nets.get(P.net, "")):
            pour_keep.add(t.pin)
    # the shapes for every tap first, shortest first, then a search on its layer for the rest: a
    # searched run laid early walled in a short one (client board U1.16's run across U1.18 -> C2.1).
    # A tap with a pad on each side of the board has no layer of its own: it goes through the board by
    # one via, as a near pair on two sides does (lay_through); a track on the pin's side to the middle
    # of a pad on the other joins nothing (the interface's U26.13 -> U31.5)
    todo.sort(key=lambda e: e[0])
    two_sided = lambda P, Q: "Both" not in (P.side, Q.side) and P.side != Q.side
    # a tap run leaves every other net's open pin its way out, as an easy run does (easy.Rows): a run
    # laid before anything is routed across the tips of the pins beside it shuts them in for good
    # (the interface's U26.17 run across U26.18 to 20)
    from . import easy as E_
    tap_rows = E_.Rows(b, r.clearance, classes.width)
    tap_served: dict = {}

    def tap_open(name, net):
        if net not in tap_served:
            nc = _NetCopper(b, net, cu.segments, through_vias)
            tops = {nc.find(("s", k)) for k in range(len(nc.segs))} | {nc.find(("v", k)) for k in range(len(nc.vias))}
            tap_served[net] = {n for n, _p in nc.pads if nc.find(n) in tops}
        return name not in tap_served[net]
    for search in (False, True):
        rest = []
        for d, t, P, Q in todo:
            # the run that leaves the pins beside it their way out is taken first; a tap is the designer's
            # line, so where no run does, the run is laid all the same and the pins it crosses are said
            # two taps to one pad share a run: the second lands on the first's run where that is nearer
            # than the pad (the interface's U34.13 and U34.17, both sensed at J9.2)
            sharing.clear()
            sharing.update(m for m in T.shared(tap_list, t) if m in tap_laid)
            path = None
            if sharing and not search:
                nc_ = _NetCopper(b, P.net, cu.segments, through_vias)
                for _d, ld in sorted(nc_.landings(P, roots={nc_.find(m) for m in sharing}, pads=False), key=lambda e: e[0]):
                    if _d >= d:
                        break
                    path, how = lay_pair(t.pin, P, ld.on, ld, me=t.pin, rows=(tap_rows, tap_open))
                    if path:
                        break
            for rows_ in ((tap_rows, tap_open), None) if not path else ():
                if two_sided(P, Q):
                    path, how = (None, how_two[t.pin]) if search else lay_through(t.pin, P, t.pad, Q, me=t.pin, rows=rows_)
                else:
                    path, how = lay_pair(t.pin, P, t.pad, Q, search=search, stretch=2.5 if search else 1.5, me=t.pin, rows=rows_)
                if path or "walls in" not in how:
                    break
                walled_how = how
            if two_sided(P, Q):
                how_two[t.pin] = how
            if path and not sharing and rows_ is None:
                how += f"; no run of it leaves the pins beside it their way out: {walled_how[walled_how.index('walls in'):]}"
            if not path:
                rest.append((d, t, P, Q, how))
                continue
            print(f"  tap {t.pin} -> {t.pad} ({b.nets[P.net]}): {how}")
            tap_laid.append(t.pin)
            tap_served.pop(P.net, None)
            laid += 1
            guarded[t.pin] = (P, T.lanes(b, t, T.pin_copper(b, P.net, t.pin, t.pad, cu.segments, through_vias, T.shared(tap_list, t))), t)
            sharing.clear()
        if search:
            for _d, t, _P, _Q, how in rest:
                unlaid.add(t.pin)
                tap_left[t.pin] = how
                print(f"  {t.said}: not laid ({how}); the router must join {t.pin} to {t.pad} alone, the grade checks it")
                near_left.append((t.pin, b.nets.get(P.net, ""), f"tap {t.pin} -> {t.pad}: {how}", t.pad))
                left += 1
        todo = [e[:4] for e in rest]
    if getattr(a, "taps_only", False):
        # pcb astar with an astar that takes --bypass: the taps laid and fenced here and no pair: the bypass
        # pairs are astar's to lay (--bypass), every other near pair too (--near)
        lines = []
    elif getattr(a, "bypass_only", False):
        # pcb astar: the taps laid and fenced here and each bypass cap's rail pad joined to the pin it serves
        # (a standing ruling: the cap at its pin by a track); every other near pair is astar's (--near)
        tapped_at = {(t.pin, t.pad.split(".")[0]) for t in tap_list}
        lines = [[cap_pad, pin] for cap_pad, pin in _bypass_pairs(a.file, b) if (pin, cap_pad.split(".")[0]) not in tapped_at]
    elif getattr(a, "bypass", False):
        lines = lines + _bypass_runs(a.file, b, lines, tap_list)
    for names in lines:
        pads = []
        for n in names:
            try:
                pads.append((n, route.find_pad(b, n)[1]))
            except SystemExit:
                print(f"  near {n}: no such pad on the board")
        if len(pads) < 2:
            continue
        tapped = [n for n, _p in pads if n in guarded]
        if tapped:
            print(f"  near {' '.join(names)}: {' '.join(tapped)} tapped, its copper is its tap run")
            pads = [q for q in pads if q[0] not in tapped]
            if len(pads) < 2:
                continue
        held = [n for n, _p in pads if n.split(".")[0] in skip]
        if held:
            print(f"  near {' '.join(names)}: {' '.join(held)} skipped, left alone")
            pads = [q for q in pads if q[0] not in held]
            if len(pads) < 2:
                continue
        # a line is placement intent from the physics and may span nets (a cap's
        # two pads with the pins they span, thermo): each net's pads on it
        # are joined, a pad alone on its net is placement only
        groups: dict[int, list] = {}
        for q in pads:
            groups.setdefault(q[1].net, []).append(q)
        for net, pads in groups.items():
            if len(pads) < 2 or not wanted(b.nets.get(net, "")):
                continue
            if among is not None and not any(n in among for n, _p in pads):
                continue
            if route_ground(b.nets.get(net, "")):
                print(f"  near {' '.join(n for n, _p in pads)}: {b.nets[net]} is the pour's and the vias', never track; placement only")
                continue
            rail = rail_of(net)
            if rail is not None:
                # a net with a pour is a rail, as ground is: only a bypass pair of the line is laid
                kept_pairs = [(n1, p1, n2, p2) for i, (n1, p1) in enumerate(pads) for n2, p2 in pads[:i] if frozenset((n1, n2)) in rail]
                rest = [n for n, _p in pads if not any(n in (e[0], e[2]) for e in kept_pairs)]
                if rest:
                    print(f"  near {' '.join(rest)}: {b.nets[net]} has a pour, each pad reaches it by its via; placement only")
                if not kept_pairs:
                    continue
            nc = _NetCopper(b, net, cu.segments, through_vias)
            # the pads the board's own copper already reaches (a track or a via of theirs): with `kept`, a pair
            # of two such pads is the board's as it is (pcb astar on a routed board, a small change)
            carry = set()
            if getattr(a, "kept", False):
                nc0 = _NetCopper(b, net, [])
                tops = {nc0.find(("s", k)) for k in range(len(nc0.segs))} | {nc0.find(("v", k)) for k in range(len(nc0.vias))}
                carry = {n for n, _p in nc0.pads if nc0.find(n) in tops}
            # the line wired as tuck placed it:
            # each pad, in the line's order, to its nearest partner already down on the
            # line, pad edge to pad edge, the pairing tuck's near pass scored (tuck.nearest_down);
            # the links laid shortest first, so a pad at its pin gets its own spoke before a longer
            # run passes it. A pair that will not lay is a placement finding, never a farther pair
            # (hard routing is placement): summer's R2.2 went to R3.1 at 5.97 mm round the
            # outside when R2.2 -> R1.2 would not lay, and the gate never saw it
            links = []
            for i, (n1, p1) in enumerate(pads[1:], 1):
                if rail is not None:
                    break
                mates = [(n, q) for n, q in pads[:i] if n.split(".")[0] != n1.split(".")[0]] or pads[:i]
                g_, partner = TK.nearest_down(p1, mates)
                links.append((g_, i, n1, p1, partner, dict(mates)[partner]))
            if rail is not None:
                links = [(TK.nearest_down(p1, [(n2, p2)])[0], i, n1, p1, n2, p2) for i, (n1, p1, n2, p2) in enumerate(kept_pairs)]
            for _g, _i, n1, p1, partner, pq in sorted(links, key=lambda e: e[:2]):
                if among is not None and n1 not in among and partner not in among:
                    continue
                if nc.find(n1) == nc.find(partner):
                    print(f"  {n1} ({b.nets[net]}): already joined by copper")
                    continue
                if n1 in carry and partner in carry:
                    print(f"  {n1} -> {partner} ({b.nets[net]}): both pads carry copper already; kept as it is")
                    continue
                # it ends on the partner's pad, or on the partner's own copper no farther than that pad
                # (a T on a stamped block's wire), never on another pad of the line
                d_pad = _octo(p1.x, p1.y, pq.x, pq.y)
                tries = [ld for d, ld in nc.landings(p1, {nc.find(partner)})
                         if ld.on == partner or (ld.kind != "pad" and d <= d_pad + 1e-6)]
                why = ""
                for ld in tries:
                    path, how = lay_pair(n1, p1, ld.on, ld)
                    if path:
                        print(f"  {n1} -> {ld.on} ({b.nets[net]}): {how}")
                        laid += 1
                        nc = _NetCopper(b, net, cu.segments, through_vias)      # the run just laid is a landing for the next
                        break
                    why = why or f"{n1} -> {partner}: {how}"
                else:
                    across = {p1.side, pq.side} == {"Top", "Bottom"}
                    if across:
                        # a pad on each side: through the board, its via beside one of them
                        link, how = lay_through(n1, p1, partner, pq)
                        if link:
                            print(f"  {n1} -> {partner} ({b.nets[net]}): {how}")
                            laid += 1
                            nc = _NetCopper(b, net, cu.segments, through_vias)
                            continue
                        why = f"{n1} -> {partner}: {how}"
                    why = why or f"{n1} -> {partner}: no landing on its layer"
                    if getattr(a, "kept", False) and b.traces and (any(lay_pair(n1, p1, ld.on, ld, dry=True)[0] for ld in tries)
                                                                  or (across and lay_through(n1, p1, partner, pq, dry=True)[0])):
                        # a routed board: the copper there is kept, so a run it blocks is the router's, not placement's
                        print(f"  {n1} ({b.nets[net]}) not laid: {why}; the copper already on the board is in its way, "
                              "so it is left to the router (pcb strip the net in the way to have it laid)")
                        kept_left.append((n1, b.nets[net], why + "; the copper already on the board is in its way", partner))
                        left += 1
                        continue
                    print(f"  {n1} ({b.nets[net]}) not laid, a placement finding: " + why)
                    near_left.append((n1, b.nets[net], why, partner))
                    left += 1
    near_cu = power.Copper(segments=_merge_runs(cu.segments))
    easy = 0
    if a.easy:
        # every other net's gaps, shortest first across the board (Kruskal): a straight, an L or one 45
        # where one fits, before the router sees the net; ground is the pour's, so never here, nor a
        # rail with an inner plane: its pads reach it by pcb via, never by track (routing.md; the
        # turn-signal's +3.3V on In2: three easy runs, 14 mm of rail on F.Cu, pcb drc's planes: line)
        from . import house as _H
        plane_nets = {n for n in _H.protected(a.file) if not route_ground(n)}
        if plane_nets:
            print(f"  easy: {' '.join(sorted(plane_nets))} left to the plane, by its vias")
        comps = {}
        for net in {p.net for c in b.components for p in c.pads if p.net >= 0}:
            name = b.nets.get(net, "")
            if not name or route_ground(name) or name in plane_nets:
                continue
            comps[net] = _NetCopper(b, net, cu.segments, through_vias)
        # each pad to every landing of its net's other groups (pads, points on tracks, vias),
        # shortest first; a run laid is a landing for the rest, its net's edges taken again
        import heapq
        edges, seq = [], 0
        # a near pad whose run would not lay is a placement finding: easy joining it by a farther pair is
        # the fallback the gate must not see past (summer R2.2 -> R3.1, 5.97 mm)
        near_open = {n for n, _net, _w, _m in near_left}

        def push(net):
            nonlocal seq
            nc = comps[net]
            for n1, p1 in nc.pads:
                if n1.split(".")[0] in skip or n1 in guarded or n1 in near_open:
                    continue
                for d, ld in nc.landings(p1):
                    if ld.kind == "pad" and (ld.on.split(".")[0] in skip or ld.on in near_open):
                        continue
                    heapq.heappush(edges, (round(d, 6), seq, n1, net, p1, ld)); seq += 1
        for net in sorted(comps):
            push(net)
        start = len(cu.segments)
        # each pin row's ways out: no easy run seals another net's open pins in (faders-b U4)
        from . import easy as E_
        rows = E_.Rows(b, r.clearance, classes.width)
        served: dict = {}            # net -> its pads that have copper of their own

        def is_open(name, net):
            if net not in served:
                nc = comps.get(net) or _NetCopper(b, net, cu.segments, through_vias)
                tops = {nc.find(("s", k)) for k in range(len(nc.segs))} | {nc.find(("v", k)) for k in range(len(nc.vias))}
                served[net] = {n for n, _p in nc.pads if nc.find(n) in tops}
            return name not in served[net]
        refused: dict = {}           # (net, pad) -> each landing refused and why, said once the net is left open
        failed: set = set()          # a run refused once is not tried again when its net's edges come round
        while edges:
            _d, _s, n1, net, p1, ld = heapq.heappop(edges)
            key = (n1, round(ld.x, 3), round(ld.y, 3))
            if key in failed or comps[net].find(n1) == comps[net].find(ld.group):
                continue
            path, how = lay_pair(n1, p1, ld.on, ld, rows=(rows, is_open))
            if not path:
                failed.add(key)
                refused.setdefault((net, n1), []).append(f"{ld.on}: {how}")
            else:
                print(f"  easy {n1} -> {ld.on} ({b.nets[net]}): {how}")
                easy += 1
                comps[net] = _NetCopper(b, net, cu.segments, through_vias)
                served.pop(net, None)
                push(net)
        # every pad still apart from its net's other copper, named with each run refused and why: a
        # skipped run said nowhere looked like no run at all (thermo U1.23-R2.1)
        for (net, n1), whys in sorted(refused.items(), key=lambda e: (b.nets.get(e[0][0], ""), e[0][1])):
            nc = comps[net]
            if len({nc.find(n) for n, _p in nc.pads}) > 1 and any(nc.find(n1) != nc.find(n) for n, _p in nc.pads):
                print(f"  easy {n1} ({b.nets[net]}) skipped: " + "; ".join(whys[:3]) + (f"; {len(whys) - 3} more" if len(whys) > 3 else ""))
        easy_cu = power.Copper(segments=_merge_runs(cu.segments[start:]))
    out = a.o or a.file
    wrote = False                              # whether `out` holds this pass's copper yet
    if near_cu.segments:
        kicad.add_copper(a.file, out, near_cu, names=b.nets)
        wrote = True
    for size in sorted({v[3:] for v in through_vias}):
        # each through link's via at its net's class size
        kicad.add_copper(out if wrote else a.file, out, power.Copper(vias=[v[:3] for v in through_vias if v[3:] == size]),
                         drill=size[1], via=size[0], names=b.nets)
        wrote = True
    if a.easy and easy_cu.segments:
        kicad.add_copper(out if wrote else a.file, out, easy_cu, names=b.nets)
        wrote = True
    for pin in unlaid | unfenced:
        guarded.pop(pin)
    if guarded:
        # a fence round each tapped pin and its run, tracks and vias: the router joins the net elsewhere,
        # and `pcb keepout --strip` takes them off after the route (routing.md)
        areas = [(lays, pts, {"tracks", "vias"}, name) for pin, (_pp, runs, t) in guarded.items()
                 for lays, pts, name in T.fences(b, t, runs)]
        areas += [(lays, pts, {"copperpour"}, f"{name} pour") for pin, (_pp, runs, t) in guarded.items() if pin in pour_keep
                  for lays, pts, name in T.pour_fences(b, t, runs)]
        kicad.keepouts_add(out if wrote else a.file, out, areas)
        print(f"  {len(guarded)} tap(s) fenced, tracks and vias, for the router: {' '.join(guarded)}; "
              "pcb keepout BOARD --strip after the route" + (f"; the pour kept off {' '.join(sorted(pour_keep))} for good" if pour_keep else ""))
    print(f"  {laid} near and tap run(s) laid; {left} pad(s) left for the router"
          + (f"; {easy} easy run(s) laid" if a.easy else "")
          + (". next: the route, over these runs (routing.md)" if a.easy else
             f". next: pcb via {out} GND, then pcb wire {out} --near --easy, the easy runs round the vias"))
    print(out)
    if not getattr(a, "quiet", False):
        _redraw(out, _load(out))
        for line in drc_report(out)[0]:
            print(line)
    if (getattr(a, "gate", False) or getattr(a, "collect", False)) and (near_left or kept_left):
        # a pad its near run could not reach stays a finding when easy joins it after by a farther pair:
        # that join is the fallback (summer R2.2 -> R3.1 at 5.97 mm round the outside);
        # the filter that read it as joined is gone.
        # A net with two pads on one part (a USB-C receptacle's A6/B6, A7/B7 between them) joins its twins
        # by a via, which no placement changes: the router's, and no finding
        twins = {}
        for c in b.components:
            seen: dict = {}
            for p_ in c.pads:
                if p_.net is not None and p_.net >= 0:
                    seen.setdefault(b.nets.get(p_.net, ""), []).append(f"{c.ref}.{p_.number}")
            for nn, ps in seen.items():
                if len(ps) > 1:
                    twins.setdefault(nn, ps)
        for nn in sorted({e[1] for e in near_left + kept_left if e[1] in twins}):
            print(f"  near {nn}: twin pins {' '.join(twins[nn])} on one part, joined by a via: the router's, not the gate's")
        near_left = [e for e in near_left if e[1] not in twins]
        kept_left = [e for e in kept_left if e[1] not in twins]
    if getattr(a, "collect", False):
        # pcb astar's and pcb report's: every run not laid, as (pad, mate, net, why), the pass's whole finding
        a.left = [{"pad": n, "mate": m, "net": net, "why": why.split(": ", 1)[-1]} for n, net, why, m in near_left + kept_left]
        a.tap_laid, a.tap_left = tap_laid, tap_left
    if getattr(a, "gate", False) and near_left:
        import re as _re
        for n, net, why, _m in near_left:
            # the parts to scoot: the pad's own, then what stands in the way (a pad of another part)
            pair, _c, how = why.partition(": ")
            ends = set(pair.split(" -> "))
            inway = [p_ for p_ in dict.fromkeys(_re.findall(r"\b[A-Z]+\d+\.\w+", how)) if p_ not in ends]
            scoot = list(dict.fromkeys([n.split(".")[0]] + [p_.split(".")[0] for p_ in inway]))
            print(f"placement: near {n} ({net}) does not lie straight to its line: {why}; scoot "
                  + " or ".join(scoot) + (f" ({' '.join(inway)} in the way)" if inway else ""))
        print(f"placement: {len(near_left)} near run(s) not laid straight; move the parts so each lies on its pin "
              f"(pcb where {a.file} REF --near PIN), then pcb wire {a.file} --near again")
        return 1
    return 0


def _prints_pin_names(board: Path) -> tuple[bool, str]:
    """Does this board print its connectors' pin names on the silk? The
    circuit file's `devboard` line says so (a breakout's first silk is its
    pin names, process.md §7). The legend bands beside each connector are
    reserved for those names; a board that prints none has no bands, and
    tuck and where put parts there (thermo: every band stood on a
    link board that prints no pin names, and U1's bypass cap could not reach its
    pin). `--bands` on tuck and where keeps them regardless."""
    try:
        from sch.circuit import parse
        from sch.project import project
        board = Path(board).resolve()
        circ = project(board).circuit
        if not (circ and circ.exists()):
            design = next((d.parent for d in board.resolve().parents if d.name == "build"), None)
            circ = project(design).circuit if design else None
        if not (circ and circ.exists()):
            return True, "no circuit file found: legend bands kept"
        if parse(circ).devboard:
            return True, "legend bands: the circuit file says `devboard`, so pin names print beside every connector"
        return False, "legend bands: none; the circuit file has no `devboard` line, so no pin names print (--bands keeps them)"
    except Exception as e:
        return True, f"legend bands kept (circuit file not read: {e})"


def _bands_for(board: Path, b, doc, force: bool = False) -> list:
    """route.legend_bands, or none on a board that prints no pin names."""
    from .route import legend_bands
    prints, note = _prints_pin_names(board)
    if prints or force:
        return legend_bands(b, doc)
    print(f"  {note}")
    return []


def circuit_file(board: Path) -> Path | None:
    """The design's circuit file for a board, or a run copy of it; None when there is none."""
    from sch.project import project
    # the board's own absolute place: `cd design/kicad; pcb tuck board.kicad_pcb`
    # gave sch.project "." as the folder, it looked in ./docs, and tuck ran
    # with no near lines, silently (power-buck-2)
    board = Path(board).resolve()
    circ = project(board).circuit
    if not (circ and circ.exists()):
        # a board in a run folder (build/pcb/route-3/r1.kicad_pcb) is named for its step, not its
        # design: the folder holding build/ is the design, and its circuit file is the one
        design = next((d.parent for d in board.resolve().parents if d.name == "build"), None)
        circ = project(design).circuit if design else None
    return circ if circ and circ.exists() else None


def _bypass_rules(board: Path) -> tuple[list, dict, list[str]]:
    """The circuit file's rules and the board's pad functions, read once:
    `_bypass_pins` resolves a chip's caps from them. Every pin a near, tap
    or bypass line names by name is a pad number here (`resolve_pins`), so
    every reader of the lines -- tuck, wire, the review packet, the score,
    the loops -- reads pads."""
    from . import kicad
    circuit = None
    try:
        from sch.circuit import parse
        circ = circuit_file(board)
        circuit = parse(circ) if circ else None
        rules = circuit.rules if circuit else []
    except Exception as e:
        # a class line still in mm is a stop, not a tuck without its near lines:
        # taken as the latter it moves parts on a misread rule, the refusal one quiet line
        if "are in mil" in str(e):
            raise SystemExit(f"tuck refused, the board is as it was: {e}")
        return [], {}, [f"bypass lines not read ({e}); caps go to any pin of their rail"]
    said = []
    if circ is None:
        try:
            from sch.project import project
            root = project(Path(board).resolve()).root
        except (Exception, SystemExit):
            root = Path(board).resolve().parent.parent
        said.append(f"no circuit file at {root}/docs: near lines not read")
    fns = kicad.pad_functions(board)
    pads = kicad.footprint_pads(board)
    # every footprint, not only those whose pads carry a pin name: the svf's
    # sheet names no pins, so U1 was on no list and `near U1A.4 C2.1` never
    # reached pad U1.4
    on_board = set(pads) | {ref for ref, _num in fns}
    resolve_pins(board, rules, circuit, fns, pads, on_board, circ)
    return board_refs(rules, on_board), fns, said


_LOUD: set = set()


def resolve_pins(board: Path, rules: list, circuit, fns: dict, pads: dict[str, dict[str, str]], on_board: set[str],
                 circ: Path | None = None) -> list[str]:
    """Each pin a near, tap or bypass line names, as the board's pad number: a pad number as it is;
    a pin name as the circuit file's own net lines read it (`net VBUS ... D1.+`: D1's one pad on
    VBUS), then the pad's pinfunction, then the part's pins.md and filed symbol. a node board's `near J1.B4A9
    D1.+` and `near R3.2 SW1.A` were dropped without a word: D1 and SW1's pads carry no pinfunction,
and a letter pin reached tuck as a KeyError. A near or tap pin no source
    resolves is said on stderr, naming the line, and taken out of it; a bypass pin is left for
    `_bypass_pins`, which says its own. The lines are rewritten in place; returns what was said."""
    import re
    import sys
    norm = lambda t: "".join(ch for ch in str(t).upper() if ch not in " _")
    # the sheet's own reading of a pin name: the net line that names REF.PIN, and the one pad of
    # REF on that net on the board (the circuit file's `net VBUS ... D1.+`)
    net_of: dict[str, set[str]] = {}
    for net, members in (getattr(circuit, "nets", None) or []):
        for m in members:
            net_of.setdefault(m, set()).add(net)
    def by_net(ref, bref, pin):
        nets = net_of.get(f"{ref}.{pin}", set())
        return {num for num, net in pads.get(bref, {}).items() if net and net in nets} if nets else set()
    def base(ref):
        m = re.fullmatch(r"([A-Za-z]+\d+)[A-Za-z]", ref)
        return m.group(1) if m and ref not in on_board and m.group(1) in on_board else ref
    info = None
    def from_parts(bref, pin):
        nonlocal info
        if info is None:
            try:
                from .loops import parts_info
                info = parts_info(board)
            except Exception:
                info = {}
        hits = {n for n, v in info.get(bref, {}).get("pins", {}).items() if norm(v.get("name", "")) == norm(pin)}
        return hits
    def by_fn(bref, pin):
        return {num for (r, num), fn in fns.items() if r == bref and norm(pin) in {norm(f) for f in fn.split("/")}}
    def first(hits):
        return sorted(hits, key=lambda v: (len(v), v))[0]
    def one(ref, pin, verb):
        bref = base(ref)
        nums = pads.get(bref)
        if not pin or nums is None or pin in nums:
            return pin
        if verb == "bypass" and by_fn(bref, pin):
            return pin                       # a name on several pads: _bypass_pins serves them all
        hits = by_net(ref, bref, pin)
        if len(hits) == 1:
            return first(hits)
        for hits in (by_fn(bref, pin), from_parts(bref, pin)):
            hits &= set(nums)
            if hits:
                return first(hits)
        return None
    said = []
    for r in rules:
        verb = getattr(r, "verb", "")
        if verb not in ("near", "tap", "bypass"):
            continue
        out, lost = [], []
        for k, (ref, pin) in enumerate(r.refs):
            if verb == "bypass" and k == 0:
                out.append((ref, pin))
                continue
            n = one(ref, pin, verb)
            if n is None:
                if verb == "bypass":
                    out.append((ref, pin))
                else:
                    lost.append(f"{ref}.{pin}")
                continue
            out.append((ref, n))
        if lost:
            where = f"{Path(circ).name if circ else 'circuit file'} line {getattr(r, 'lineno', 0) or '?'}"
            bref = base(lost[0].split('.')[0])
            have = sorted(pads.get(bref, ()), key=lambda v: (len(v), v))
            msg = (f"{where}: `{r.text()}`: {', '.join(lost)} names no pad by number or pin name "
                   f"({bref}'s pads: {' '.join(have[:16])}{' ...' if len(have) > 16 else ''}); "
                   + ("the line keeps the rest" if len(out) >= 2 else "the line is not read"))
            said.append(msg)
            key = (str(board), msg)
            if key not in _LOUD:
                _LOUD.add(key)
                print(f"  LINE NOT MET: {msg}", file=sys.stderr)
        r.refs = out
    rules[:] = [r for r in rules if getattr(r, "verb", "") not in ("near", "tap") or len(r.refs) >= 2]
    return said


def board_refs(rules: list, on_board: set[str]) -> list:
    """The circuit file's lines with a split part's unit (U1A) read as the
    board's one footprint (U1): the sheet draws units, the board places one
    package, and `near U1A.4 C9.1` is pad U1.4 (svf)."""
    import re
    def base(ref):
        m = re.fullmatch(r"([A-Za-z]+\d+)[A-Za-z]", ref)
        return m.group(1) if m and ref not in on_board and m.group(1) in on_board else ref
    for r in rules:
        r.refs = [(base(ref), pin) for ref, pin in r.refs]
    return rules


def _bypass_pins(chip: str, rules: list, fns: dict, pads: set[str] = frozenset()) -> tuple[dict[str, set[str]], list[str]]:
    """The `bypass CAP REF.PIN ...` lines that name `chip`: cap -> the chip's
    pad numbers, a pin given by name found through the pad's pinfunction;
    and a line to print for each."""
    norm = lambda t: t.lower().replace(" ", "").replace("_", "")
    by_fn: dict[str, set[str]] = {}
    for (ref, num), fn in fns.items():
        if ref == chip:
            for part in fn.split("/"):
                by_fn.setdefault(norm(part), set()).add(num)
    nums = {num for (ref, num) in fns if ref == chip} | set(pads)      # the footprint's own numbers: the svf's pads carry no names
    serve, said = {}, []
    for r in rules:
        if r.verb != "bypass" or r.name == "bulk" or not any(ref == chip for ref, _ in r.refs[1:]):
            continue
        cap = r.refs[0][0]
        pads: set[str] = set()
        for ref, pin in r.refs[1:]:
            if ref == chip:
                pads |= {pin} if pin in nums else by_fn.get(norm(pin), set())
        if pads:
            serve[cap] = pads
            said.append(f"bypass: {cap} is for {chip}." + f", {chip}.".join(sorted(pads, key=lambda v: (len(v), v))))
        else:
            said.append(f"bypass: {cap} names a pin {chip} does not have ({' '.join(p for _, p in r.refs[1:])}); it goes to any pin of its rail")
    return serve, said


def _tuck_kicad(a) -> int:
    """tuck on a KiCad board: the same algorithm on the Board pcb.kicad
    reads; moves and wires written back as KiCad writes them; the look
    is KiCad's render beside ours. Several anchors (U11:180 U5:180 U3) tuck
    in turn in one call, one render at the end: fourteen calls took fourteen
    renders and fifteen minutes on Micro J. Which part anchors a block
    is the caller's choice, never a rule."""
    from . import kicad
    if not a.o:
        _keep(a.file, "tuck")
    import json
    bf = a.blocks or _work(a.file) / "blocks.json"
    if a.blocks and bf.exists():
        data = json.loads(bf.read_text())
    else:
        data = _blocks(a.file)                     # the board's groups first
    blocks = data.get("blocks", {}) if data else {}
    if not (data and data.get("power")):
        raise SystemExit("no power nets known (build/pcb/blocks.json): a tuck that counts ground as signal serves the wrong pins; run seed first")
    out = a.o or a.file
    # read once for every anchor: the rules, the connectors' legend bands (connectors
    # never move), the pad functions and the circuit's bypass and tuck lines
    from lcsc2kicad import sx
    from .route import legend_bands
    r = kicad.rules(a.file)
    for n in r.notes:
        print(f"  {n}")
    b0 = kicad.load(a.file)
    bands = _bands_for(a.file, b0, sx.parse(a.file.read_text(encoding="utf-8"))[0], a.bands)
    rules, fns, said = _bypass_rules(a.file)
    for line in said:
        print(f"  {line}")
    plan = tuck_plan(a.chip, rules, a.gap)
    if not plan:
        raise SystemExit("no anchors: name them (pcb tuck BOARD U11:180 U3 ...) or write `tuck REF [MIL]` lines in the circuit file beside its block lines")
    if not a.chip:
        print(f"  anchors from the circuit file's tuck lines")
    if len(plan) > 1:
        print("  anchors: " + ", ".join(f"{c} at {g:g} mil" if g is not None else c for c, g in plan))
    once = (r, bands, rules, fns)
    src = a.file
    last = {}
    # several anchors: each one's work stands for the anchors after it (ch32 alone: U2's
    # tuck moved C2 off U3 and moved U1 itself, and said nothing). An anchor done, and a part
    # its near lines placed, are held; a part its pin-by-pin pass placed is held unless a
    # later anchor's near line names it
    done = {"anchors": set(), "by_line": set(), "by_pass": set()}
    for chip, gap in plan:
        if len(plan) > 1:
            print(f"  -- {chip}")
        res = _tuck_kicad_one(a, src, out, data, chip, gap, once, done)
        last.update({x.ref: (chip, x) for x in res if x.moved or x.ref not in last})
        done["anchors"].add(chip)
        for x in res:
            if x.moved and "parked" not in x.note:
                if x.note.startswith("near:"):
                    done["by_line"].add(x.ref)
                    done["by_pass"].discard(x.ref)
                else:
                    done["by_pass"].add(x.ref)
        src = out
    print(out)
    b2 = kicad.load(out)
    left = _tuck_left(out, b2, last, blocks)
    for line in placement_findings(b2):
        if not any(line.startswith(f"OFF BOARD: {ref} ") for ref, _w in left):
            print(line)
    if left:
        print(f"still to place, {len(left)} part(s): " + " ".join(ref for ref, _w in left))
        for ref, why in left:
            print(f"  {ref:5} {why}")
    _redraw(out, b2, f"  tuck {' '.join(c for c, _g in plan)}")
    png = _work(out) / "tiles" / "look-kicad.png"
    if kicad.render(out, png):
        print(png)
    print("look, then answer: is this tighter? what would you move first?")
    return 0


def anchor_gap(mil: float | None, chip) -> tuple[float | None, str]:
    """(gap mil, why) for one anchor: a number named for it (REF:MIL, a
    `tuck REF MIL` line, --gap) wins; else None, and each pin's own gap,
    tuck.standoff of its row, said per row kind."""
    from . import tuck as T
    if mil is not None:
        return mil, "named"
    if chip is None:
        raise SystemExit("the anchor is not on the board: no rows to read its gap by")
    return None, T.gaps_said(chip)


def say_gap(gap: float | None, why: str) -> float | None:
    """Print the gap line; the named gap in mm for tuck, or None for each
    pin's own (tuck.Rows: tuck.standoff, the rule put and report hold)."""
    if gap is not None:
        print(f"  gap off the chip: {gap:g} mil, pad edge to pad edge, named")
        return gap * 0.0254
    print(f"  gap off the chip, pad edge to pad edge, per row (tuck.standoff): {why}")
    return None


def tuck_plan(specs: list[str], rules: list, gap: float | None) -> list[tuple[str, float | None]]:
    """(anchor, gap mil) in order: the command line's REF or REF:MIL, or with
    none named, the circuit file's `tuck REF [MIL]` lines as written. The
    list and the gaps are the designer's choice and live in the design, not
    in a shell history (Micro J: fourteen anchors retyped every run).
    A gap of None is left to anchor_gap."""
    if specs:
        plan = []
        for spec in specs:
            ref, _, mil = spec.partition(":")
            try:
                plan.append((ref, U.to_mm(mil, f"{ref}'s gap") / U.MIL if mil else gap))
            except ValueError as e:
                raise SystemExit(f"{spec}: an anchor is REF or REF:MIL (U11:180); {e}")
        return plan
    return [(r.refs[0][0], r.mil or gap) for r in rules if getattr(r, "verb", "") == "tuck"]


def _saved_layout(board: Path, block: str) -> Path | None:
    """The library board of the block this design pasted as `block` (the
    circuit file's `# ---- NAME: LIB pasted from the library` line), when
    the library block has one: tuck names it, and goes on with its own job."""
    import re
    try:
        from sch.card import LIBRARY
        from sch.project import project
        circ = project(Path(board).resolve()).circuit
        text = circ.read_text(errors="replace") if circ and circ.exists() else ""
    except Exception:
        return None
    m = re.search(rf"^# ---- {re.escape(block)}: (\S+) pasted from the library", text, re.M)
    if not m:
        return None
    lib = LIBRARY / m.group(1)
    hit = lib / "kicad" / f"{m.group(1)}.kicad_pcb"
    return hit if hit.exists() else None


def tuck_held(done: dict, chip: str, named: set[str]) -> set[str]:
    """What a later anchor of one call holds (ch32 alone: the last
    anchor won): every anchor before it, every part their near lines placed,
    and every part their pin-by-pin passes placed that none of its own near
    lines names."""
    return (set(done.get("anchors", ())) | set(done.get("by_line", ()))
            | (set(done.get("by_pass", ())) - named)) - {chip}


def _tuck_kicad_one(a, src: Path, out: Path, data: dict, chip: str, gap: float, once, done: dict | None = None) -> None:
    """One anchor: `src` loaded, its block tucked, written to `out`. `done`:
    what the call's earlier anchors did (anchors, parts placed by near lines,
    parts placed pin by pin), held for this one as _tuck_kicad says."""
    from . import kicad, tuck as T
    r, bands, rules, fns = once
    b = kicad.load(src)
    blocks, power = data.get("blocks", {}), set(data.get("power", []))
    # held for this run only, never written: every connector (the seed's list)
    # and anything named in --hold. A lock in the file hides the part from
    # KiCad's selection
    hold = set(data.get("connectors", []))
    # a connector by its ref too: the seed's list missed power-buck's J1 (label PWR-IN), and
    # tuck carried it onto Q1's drain pins. Connectors are put, never tucked
    hold |= {c.ref for c in b.components if re.match(r"(J|CN|P|X|CON|USB)\d", c.ref)}
    hold |= {h for h in (a.hold or "").replace(",", " ").split() if h}
    hold.discard(chip)
    for c in b.components:
        if c.ref in hold:
            c.locked = True
    if hold:
        print(f"  held for this run: {' '.join(sorted(hold))}")
    mine = sorted(((len(refs), name, refs) for name, refs in blocks.items() if chip in refs))
    if mine:
        _, name, refs = mine[0]
        block = set(refs); print(f"  block {name}: " + " ".join(refs))
        saved = _saved_layout(src, name)
        if saved:
            print(f"  {name} was pasted from {saved.parent.parent.name}, which has a saved layout: "
                  f"`pcb stamp {a.file} {saved.parent.parent} --block {name}` puts it down as drawn")
    else:
        raise SystemExit(f"{chip} is in no block: build/pcb/blocks.json is missing or does not name it. "
                         f"A tuck with no block moves every part that shares a net (it drags the connectors); run seed first, or --blocks FILE")
    if b.component(chip) is None:
        raise SystemExit(f"no component {chip!r}")
    gap = say_gap(*anchor_gap(gap, b.component(chip)))
    # a track from an earlier tuck of this block is not an obstacle to this
    # one: it goes with the part it served (a second tuck of U5 parked four
    # caps on "trace", output-board); apply_tuck drops what is left hanging
    movable = block - {chip}
    stale = {(round(p.x, 3), round(p.y, 3)) for c in b.components if c.ref in movable for p in c.pads}
    b.traces = [t for t in b.traces if not any((round(x, 3), round(y, 3)) in stale for x, y, *_ in t.points)]
    serve, said = _bypass_pins(chip, rules, fns, {p.number for p in b.component(chip).pads} if b.component(chip) else set())
    for line in said:
        print(f"  {line}")
    # every line of the block, whatever its nets: those naming the anchor or a block part, and on
    # through the two-pad parts they name (hbridge: the block was U2 alone, and the ground
    # knot's `near R4.2 C8.2` was never read)
    near = T.block_lines(b, chip, block, [[_pad_by_name(b, fns, ref, pin) for ref, pin in r_.refs] for r_ in rules
                                          if getattr(r_, "verb", "") == "near"], hold)
    done = done or {}
    earlier = {ref for ref in tuck_held(done, chip, {ref for g in near for ref, _p in g})
               if b.component(ref) is not None and ref not in hold}
    if earlier:
        for c in b.components:
            if c.ref in earlier:
                c.locked = True
        hold |= earlier
        print(f"  held, as this call's earlier anchors left them: {' '.join(sorted(earlier))}")
    for g in near:
        print("  near: " + " ".join(f"{ref}.{pin}" for ref, pin in g))
        for ref, pin in g:
            c = b.component(ref)
            if c is not None and not any(k.number == pin for k in c.pads):
                print(f"  near: {ref}.{pin} is no pad of {ref} (by number or pin name); that link is not met")
    # a part still where seed dropped it stands nowhere yet: no wall, and no partner (power-buck-2:
    # the seed's scatter inside the outline walled L1 off U1's SW pin)
    fresh = _unplaced(src, b) - {chip} - set(hold)
    classes = kicad.NetClasses(src)          # easy's widths and clearances: a near line is placed to the run easy lays
    was = {c.ref: (c.x, c.y) for c in b.components}
    res = T.tuck(b, r, chip, a.reach, lie=a.lie, block=block, power=power, gap=gap, bands=bands, serve=serve, near=near,
                 unplaced=fresh, width_of=classes.width, pad_rule=_dru_clearances(src), seed_at=_seed_poses(src))
    kicad.apply_tuck(src, res, r.width, out)
    chip_side = b.component(chip).side
    follow = {x.ref: chip_side for x in res if x.moved and b.component(x.ref) is not None and b.component(x.ref).side != chip_side}
    if follow:
        kicad.set_sides(out, follow, out)
        print(f"  {', '.join(sorted(follow))} take {chip}'s side ({chip_side.lower()}): a tucked part sits with its chip")
    for x in res:
        # a part already down that this tuck moves says so: one an earlier anchor placed, or one of
        # another block not at the seed's spot (a later anchor's line may move what a pass put down)
        if x.moved and x.ref in was and (x.ref in done.get("by_pass", ()) or (x.ref not in block and x.ref not in fresh)):
            x.note += f"; moved {x.ref} from ({was[x.ref][0]:.2f}, {was[x.ref][1]:.2f})"
        kind = "tucked" if x.wires else ("locked" if x.note.startswith("locked") else ("placed" if x.moved else "left") if "parked" not in x.note else "parked")
        print(f"  {x.ref:5} {kind:6}  {x.note}" + (f"  at ({x.where[0]:.2f}, {x.where[1]:.2f}) {x.where[2]:.0f} deg, {len(x.wires)} wire(s)" if x.moved else ""))
    nlock = sum(x.note.startswith("locked") for x in res)
    print(f"{sum(bool(x.wires) for x in res)} tucked and wired, {sum(x.moved and not x.wires and 'parked' not in x.note for x in res)} placed unwired, {sum('parked' in x.note for x in res)} parked" + (f", {nlock} locked and left" if nlock else ""))
    return res


def _pad_by_name(b, fns: dict, ref: str, pin: str) -> tuple[str, str]:
    """(ref, pad number) for a near line's pin: a pad number as it is, a pin
    name (`near U1.SW L1.2`, the boost block's) through the board's pad
    functions, so a block written in names reaches its pads."""
    c = b.component(ref)
    if c is None or any(k.number == pin for k in c.pads):
        return ref, pin
    hits = sorted({num for (r, num), fn in fns.items() if r == ref and pin.upper() in {f.upper() for f in fn.split("/")}})
    return (ref, hits[0]) if hits else (ref, pin)


def _tuck_left(out: Path, b, last: dict, blocks: dict | None = None) -> list[tuple[str, str]]:
    """Every part a tuck leaves unplaced, each with why and its `pcb where` line: the ones it parked,
    the ones it left for another pin, and every part not wholly inside the outline (svf run 4, row 17:
    D1 and D2 parked, and 14 parts left off the board by the seed's scatter, with no line saying so;
    run 5, row 17: R7, R8 and R15 half on it, left out). A part is on the board when its whole
    courtyard is; a connector may overhang its edge, so a J counts only when clear of it."""
    import re
    from .route import extent
    def yard(c):
        pts = [p for s in c.shapes if s.layer.endswith("Courtyard") for p in s.points]
        if not pts:
            return extent(c)
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)
    left = {}
    for ref, (chip, x) in last.items():
        if "parked" in x.note:
            pin = re.search(rf"no spot on ({re.escape(chip)}\.[^/\s;]+)", x.note)
            left[ref] = (f"parked beside the block: {x.note.split('; parked')[0]}; "
                         f"`pcb where {out} {ref}" + (f" --near {pin.group(1)}`" if pin else "`"))
        elif not x.moved and "; left for `pcb where " in x.note:
            why, cmd = x.note.split("; left for ", 1)
            left[ref] = f"{why}; {cmd.replace('pcb where ', f'pcb where {out} ', 1)}"
    if b.outline:
        xs = [p[0] for p in b.outline]; ys = [p[1] for p in b.outline]
        for c in b.components:
            if c.mounting or c.ref in left:
                continue
            x0, y0, x1, y1 = extent(c)
            cx0, cy0, cx1, cy1 = yard(c)
            if (not c.ref.startswith("J") and not (x1 < min(xs) or x0 > max(xs) or y1 < min(ys) or y0 > max(ys))
                    and (cx0 < min(xs) - 0.01 or cx1 > max(xs) + 0.01 or cy0 < min(ys) - 0.01 or cy1 > max(ys) + 0.01)):
                left[c.ref] = f"crosses the outline; `pcb where {out} {c.ref}`"
                continue
            if x1 < min(xs) or x0 > max(xs) or y1 < min(ys) or y0 > max(ys):
                mine = sorted((len(r_), n, r_) for n, r_ in (blocks or {}).items() if c.ref in r_ and len(r_) > 1)
                anchors = {ch for ch, _x in last.values()}
                chips = sorted(anchors & set(mine[0][2])) if mine else []
                if (c.ref in last or c.ref in anchors) and mine:
                    # a section staged off the board on purpose (sections.md) comes in whole
                    left[c.ref] = (f"off the board with block {mine[0][1]}, as this tuck left it; "
                                   f"`pcb put {out} \"move {mine[0][1]} DX DY\"` brings the block in whole")
                    continue
                why = ("off the board, as this tuck left it" if c.ref in last or c.ref in anchors
                       else f"off the board: in block {mine[0][1]}, on no pin a tuck around {' '.join(chips)} serves" if chips
                       else f"off the board: in block {mine[0][1]}, which no anchor here tucks" if mine else "off the board, in no block")
                left[c.ref] = (f"{why}; `pcb where {out} {c.ref}`"
                               + (f", or a tuck around {mine[0][1]}'s anchor" if mine and not chips and c.ref not in last else ""))
    key = lambda kv: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", kv[0])]
    return sorted(left.items(), key=key)


def _keepout(a) -> int:
    """pcb keepout: a keepout grown, and run to the board edge it faces (kicad.keepout_grow)."""
    from . import kicad
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("keepout works on a KiCad board")
    if not a.o:
        _keep(a.file, "keepout")
    out = a.o or a.file
    if a.strip is not None:
        names = kicad.keepout_strip(a.file, out, a.strip or None)
        what = f"named {a.strip!r}" if a.strip else "fencing tracks or vias only (pour, pad and footprint keepouts stay)"
        print(f"  {len(names)} keepout(s) {what} off the board" + (": " + " ".join(sorted(set(names))) if names else ": none to strip"))
        print(out)
        if not a.o and names:
            print(f"undo: pcb back {a.file} before-keepout")
        return 0
    if a.taps:
        # a routed board: the pour kept off each ground tap and its run, as pcb wire --near fences a fresh one
        from . import taps as T, route
        b = kicad.load(a.file)
        taps, _notes = T.read(a.file)
        poured = {net for _lay, net, _polys in T._fills(a.file)}
        areas, said = [], []
        for t in taps:
            P = route.find_pad(b, t.pin)[1]
            net = b.nets.get(P.net, "")
            if net not in poured:
                continue                                   # a tap on a net with no pour has nothing to keep off
            cu = T.pin_copper(b, P.net, t.pin, t.pad, mates=T.shared(taps, t))
            areas += [(lays, pts, {"copperpour"}, f"{name} pour") for lays, pts, name in T.pour_fences(b, t, T.lanes(b, t, cu))]
            said.append(f"{t.pin} ({net})")
        if areas:
            kicad.keepouts_add(a.file, out, areas)
        print(f"  the pour kept {T.POUR_GAP} mm off {len(said)} tap(s) and their runs: {' '.join(said) or 'none on a poured net'}")
        print(out)
        print(f"next: pcb drc {out}: it refills, and its taps: line says whether each tap is kept")
        if not a.o and areas:
            print(f"undo: pcb back {a.file} before-keepout")
        return 0
    if a.add:
        rect, pts = None, None
        if a.lane:
            try:
                (p1, p2) = [tuple(float(v) for v in w.split(",")) for w in a.lane]
                assert len(p1) == 2 and len(p2) == 2 and a.width > 0
                pts = kicad.lane_polygon(p1, p2, a.width)
            except (ValueError, AssertionError):
                raise SystemExit("--lane X1,Y1 X2,Y2 --width MIL: two board-frame points and a positive width in mil")
        else:
            try:
                rect = tuple(float(v) for v in a.rect.split(","))
                assert len(rect) == 4
            except (AttributeError, ValueError, AssertionError):
                raise SystemExit("--add LAYER[,LAYER] wants --rect X,Y,W,H (board frame, (X, Y) the bottom-left corner) or --lane X1,Y1 X2,Y2 --width W")
        forbid = {f.strip() for f in a.forbid.split(",") if f.strip()}
        bad = forbid - {"tracks", "vias", "pads", "copperpour", "footprints"}
        if bad:
            raise SystemExit(f"--forbid: tracks, vias, pads, copperpour, footprints; not {', '.join(sorted(bad))}")
        layers = [l.strip() for l in a.add.split(",") if l.strip()]
        kicad.keepout_add(a.file, out, layers, rect, forbid, a.name or "fence", pts=pts)
        where = f"lane {a.lane[0]} to {a.lane[1]}, {U.mil(a.width)} wide" if a.lane else f"at {a.rect}"
        print(f"  keepout {a.name or 'fence'} on {', '.join(layers)} {where}: {', '.join(sorted(forbid))} not allowed")
        print(out)
        if not a.o:
            print(f"undo: pcb back {a.file} before-keepout")
        return 0
    sides = tuple(x.strip() for x in a.sides.split(",") if x.strip())
    bad = [x for x in sides if x not in ("left", "right", "top", "bottom")]
    if bad:
        raise SystemExit(f"--sides: left, right, top, bottom, not {', '.join(bad)}")
    rep = kicad.keepout_grow(a.file, out, a.grow, a.to_edge, a.name, sides)
    w = lambda q: f"({q[0]:.2f}, {q[1]:.2f})-({q[2]:.2f}, {q[3]:.2f}), {q[2] - q[0]:.1f} x {q[3] - q[1]:.1f} mm"
    print(f"  keepout {w(rep['was'])} -> {w(rep['now'])}" + (f"; run to the {rep['side']} edge" if rep["side"] else ""))
    for line in drc_report(Path(out))[0]:
        if "keepout" in line or "rule_area" in line or "error(s)" in line:
            print(line)
    print(out)
    print(f"next: pcb look {out} --blocks")
    if not a.o:
        print(f"undo: pcb back {a.file} before-keepout")
    return 0


def _tuck(a) -> int:
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit(f"{a.file.name}: tuck takes a KiCad board (.kicad_pcb)")
    return _tuck_kicad(a)


def _fail_tiles(file: Path, b, notes: list[str], tag: str) -> None:
    """A small picture per pad the copper could not reach: the pad ringed,
    every blocker the note names ringed and labelled, the note under it.
    The report named the blocker already; a picture is faster."""
    import re
    for n in notes:
        m = re.match(r"([A-Za-z]+\d+)\.([A-Za-z0-9_]+)\b.*?: no ", n)
        if not m:
            continue
        c = b.component(m.group(1))
        p = next((q for q in c.pads if q.number == m.group(2)), None) if c else None
        if p is None:
            continue
        R = 4.0
        marks = [("circle", (p.x, p.y, max(p.style.width, p.style.height or p.style.width) / 2 + 0.3), f"{c.ref}.{p.number}")]
        for ref, num in re.findall(r"([A-Za-z]+\d+)\.([A-Za-z0-9_]+)", n.split("in the way:")[-1]):
            cc = b.component(ref)
            q = next((k for k in cc.pads if k.number == num), None) if cc else None
            if q is not None and (ref, num) != (c.ref, p.number):
                marks.append(("circle", (q.x, q.y, max(q.style.width, q.style.height or q.style.width) / 2 + 0.3), f"{ref}.{num}"))
        tile = _work(file) / "tiles" / f"fail-{tag}-{c.ref}.{p.number}.svg"
        tile.parent.mkdir(parents=True, exist_ok=True)
        tile.write_text(to_svg(b, (p.x - R, p.y - R, p.x + R, p.y + R), 30.0, f"{file.name}  {tag}  {c.ref}.{p.number}  30 px/mm", [n], marks=marks))
        conv = _rsvg()
        if conv:
            subprocess.run([conv, str(tile), "-o", str(tile.with_suffix(".png"))], check=False)
            print(f"  {tile.with_suffix('.png')}")
        else:
            print(f"  {tile}")


def sx_doc(path: Path) -> list:
    from lcsc2kicad import sx
    return sx.parse(path.read_text(encoding="utf-8"))[0]


def _copper(a, kind: str) -> int:
    """ground: a via beside every surface-mount ground pad and a pour per
    layer; bus: a supply as a bottom-layer bus with top-layer drops;
    fanout: a stub and a via off every pin of one part."""
    from . import kicad, power
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit(f"{kind} is for a KiCad board")
    if kind == "ground" and a.drops:
        return _drops(a)
    if kind == "ground":
        # the house via, 0.6 / 0.3 mm (24/12 mil), unless given
        a.via, a.drill = a.via or 0.6, a.drill or 0.3
        a.width = 0.3 if a.width is None else a.width
        a.clearance = 0.2 if a.clearance is None else a.clearance
    _keep(a.file, kind)
    b = kicad.load(a.file)
    r = kicad.rules(a.file)
    if kind == "fanout":
        # the board's own rules (no special 5 mil rule for an escape) and the Default class's via
        dflt = _default_class(a.file)
        via, drill = a.via or dflt.get("via_diameter"), a.drill or dflt.get("via_drill")
        if not via or not drill:
            via, drill = via or 0.6, drill or 0.3
            print(f"  no Default net class via in {a.file.with_suffix('.kicad_pro').name}: {U.via(via, drill)}")
        a.via, a.drill = via, drill
        if a.clearance is not None:
            r = type(r)(r.width, a.clearance, r.notes)
        print(f"  via {U.via(a.via, a.drill)}, clearance {U.mil(r.clearance)}, a classed net's own where wider")
    else:
        if kind == "bus":
            _bus_width(a, b)
        r = type(r)(a.width, a.clearance, r.notes)
    if kind == "ground":
        # another net's pour fences its area off on F.Cu and B.Cu; on an inner layer only
        # where this net pours that layer too. The +12V plane on In2 under an In1 GND plane
        # takes a ground via with an antipad, and the via still reaches ground on In1
        zones = kicad.zone_polys(a.file) if a.stitch else []
        mine = {l for net, lays, _, _pri in zones if net == a.net for l in lays}
        fences = [pts for net, lays, pts, _pri in zones if net != a.net
                  and any(l in ("F.Cu", "B.Cu", "*.Cu", "F&B.Cu") or l in mine for l in lays)] if a.stitch else None
        cu = (power.stitch(b, r, net=a.net, via=a.via, fences=fences) if a.stitch
              else power.ground(b, r, net=a.net, via=a.via, drill=a.drill, stub=a.width))
    elif kind == "thermal":
        # a pour of another net is in no via's way, outer or inner: KiCad's fill stands off the via (VNEG's and
        # -5VA's exposed pads over the interface's ground pours had every via refused, and the route with them)
        clr = board_clearance(a.file)
        if any(getattr(a, k, None) is not None for k in ("grid", "pitch", "via", "drill")):
            # a flag given is the builder's say: that box and via in every pad named
            plan = [((2 if a.grid is None else a.grid, a.via or 0.6, a.drill or 0.3), list(a.refs))]
            said, unfit = [], []
        else:
            # none given: each pad takes what its paste has room for (four, one, the class's smaller via, none)
            dflt = _default_class(a.file)
            plan, said, unfit = power.thermal_plan(b, a.refs, small=(dflt.get("via_diameter"), dflt.get("via_drill")), gap=a.paste_gap)
        # every pad's vias are found before one is written: a ref the verb refuses leaves the board as it was
        laid = [(cfg, power.thermal(b, refs, grid=cfg[0], pitch=a.pitch, via=cfg[1], clearance=clr)) for cfg, refs in plan]
        cu = power.Copper(notes=list(said), bare=list(unfit))
        for _cfg, part in laid:
            cu.vias += part.vias
            cu.notes += part.notes
            cu.bare += part.bare
    elif kind == "fanout":
        from . import house
        named = {n for n in (a.net or "").replace(",", " ").split() if n}
        every = house.diff_pairs(b.nets.values(), a.file)
        slow = house.matched_pairs(every, a.file)          # a thermocouple's legs fan out as any signal
        pairs = {x for pr in every if pr not in slow for x in pr}
        nets, skip = named, set() if named else pairs
        part = b.component(a.ref)
        if not named and part is not None and len(b.through()) == 2:
            # two layers: only what must change layer (Micro J: a via on every
            # signal pin of U11 walled USB_G4_DP in); ground is pcb via's, pairs route first
            mine = {b.nets.get(p.net, "") for p in part.pads if p.net is not None and p.net > 0}
            base = mine if a.signals else mine & power.layer_nets(a.file, b)
            nets = {n for n in base if n and not house.GROUND.match(n) and not power.nc(n)} - pairs
            print(f"  two layers: {'every signal' if a.signals else 'power and plane'} pins only, ground left to pcb via"
                  + (f", the pairs {' '.join(sorted(pairs & mine))} to the pair route" if pairs & mine else "")
                  + ("" if a.signals else "; --signals for the rest"))
            if not nets:
                print(f"  {a.ref}: no pin to fan out")
                return 0
        from . import taps as T
        tapped = {t.pin for t in T.read(a.file)[0]}
        last = {n for n in b.nets.values() if n and house.GROUND.match(n)} | set(power.layer_nets(a.file, b))
        pads_net = {f"{cc.ref}.{pd.number}": b.nets.get(pd.net, "") for cc in b.components for pd in cc.pads}
        near_pads = {pd for pd in T.near_pads(a.file) if not house.GROUND.match(pads_net.get(pd, "") or "")}
        cu = power.fanout(b, r, a.ref, via=a.via, drill=a.drill, nets=nets, skip=skip, tapped=tapped, last=last, near_pads=near_pads,
                          reach=a.reach, classes=_class_clearances(a.file, b.nets.values()), hole_gap=_hole_to_hole(a.file), nc=a.nc,
                          edge=kicad.edge_clearance(a.file) or 0.0, sliver=_sliver(a.file))
    else:
        pins = {t for t in (a.pins or "").replace(",", " ").split() if t}
        xspan = tuple(float(v) for v in a.x.split(",")) if a.x else None
        joins = [tuple(float(v) for v in j.split(",")) for j in (a.join or [])]
        cu = power.bus(b, r, a.net, y=a.y, width=a.width, via=a.via, drill=a.drill,
                       pins=pins or None, xspan=xspan, joins=joins, layer=a.bus_layer)
        cu.notes.insert(0, a.width_why)
        _bus_pours(a, cu, b)
    out = a.o or a.file
    if kind == "thermal":
        src = a.file
        for (_grid, via, drill), part in laid or [(power.THERMAL_TRIES[0], power.Copper())]:     # each size of via in its own pass
            kicad.add_copper(src, out, part, drill=drill, via=via, names=b.nets, open_vias=True)
            src = out
        # the vias stay open and the paste stands off them, so no solder is printed on a barrel
        cu.notes += kicad.paste_windows(out, out, {r: {p.number for p in power.thermal_pad(b.component(r))} for r in a.refs},
                                        gap=a.paste_gap)
    else:
        kicad.add_copper(a.file, out, cu, drill=a.drill, via=a.via, names=b.nets)
    for n in cu.notes:
        print(f"  {n}")
    print(f"  {len(cu.segments)} track(s), {len(cu.vias)} via(s), {len(cu.zones)} pour(s) written")
    print(out)
    if kind == "thermal" and getattr(a, "quiet", False):
        # pcb astar's: no picture, no DRC (its own follows); the pads no via fits in are in a.bare
        a.bare = list(cu.bare)
        return 1 if cu.bare else 0
    b2 = _load(out)
    _redraw(out, b2, f"{kind} {' '.join(a.refs) if kind == 'thermal' else (a.net if kind != 'fanout' else a.ref)}")
    if kind != "thermal":
        _fail_tiles(out, b2, cu.notes, kind if kind == "ground" else (a.net if kind == "bus" else a.ref))
    for line in drc_report(out)[0]:                                   # the number wanted after every copper pass
        print(line)
    if "(filled_polygon" in out.read_text(encoding="utf-8"):
        # a GND via in the old fill of the +12V plane on In2 read as 21 clearance
        # errors that a refill showed were none
        print(f"  the pours carry fills from before this {kind}: a finding against a pour may be stale; pcb drc {out} says what is real")
    return 1 if kind == "thermal" and cu.bare else 0


def _bus_width(a, b) -> None:
    """The bus's layer as a copper index (a.bus_layer) and its width: --width,
    else --amps by IPC-2221 on that layer's copper, else the net's class where
    wider than Default, else 0.5 mm; a.width_why says which."""
    from . import kicad, power
    idx = kicad.copper_index(sx_doc(a.file))
    if a.layer not in idx:
        raise SystemExit(f"bus: no copper layer {a.layer} on this board; it has {', '.join(sorted(idx, key=idx.get))}")
    a.bus_layer = idx[a.layer]
    inner = a.layer.startswith("In")
    if a.width is not None:
        a.width_why = f"{a.net}: {U.mil(a.width)} wide, as given"
    elif a.amps:
        oz = power.copper_oz(a.file, a.layer)
        a.width = round(max(0.2, power.ipc2221_width(a.amps, oz, inner)), 3)
        a.width_why = (f"{a.net}: {U.mil(a.width)} wide, IPC-2221 for {a.amps:g} A at a 10 C rise on {a.layer} "
                       f"({'inner' if inner else 'outer'}, {oz:g} oz)")
    else:
        cls = dict(power._classes(a.file))
        if a.net in cls:
            a.width = cls[a.net]
            a.width_why = f"{a.net}: {U.mil(a.width)} wide, its class's track width (--amps sizes it to the current)"
        else:
            a.width = 0.5
            a.width_why = f"{a.net}: {U.mil(a.width)} wide, no class wider than Default and no --amps"


def _bus_pours(a, cu, b) -> None:
    """KiCad fills the pours with the bus and without, on copies, before the
    bus is written: a bus that splits another net's pour on its layer, or
    leaves a pad that touched that pour touching none, is refused, named
    (faders A: the +5V bus on the bottom split the ground pour, and the
    band was drawn by hand from pour rectangles on the top)."""
    import tempfile
    from . import kicad, power
    with tempfile.TemporaryDirectory(prefix="pcb-bus-") as tmp:
        trial = Path(tmp) / a.file.name
        kicad.add_copper(a.file, trial, cu, drill=a.drill, via=a.via, names=b.nets)
        found, why = power.pour_cuts(a.file, trial, a.layer, a.net)
    if why:
        print(f"  NOT CHECKED: whether the bus splits a pour on {a.layer}: {why}")
        return
    if found:
        raise SystemExit(f"{a.net}: the bus on {a.layer} is refused, it cuts another net's pour there:\n  "
                         + "\n  ".join(found)
                         + "\n  another --y, another --layer, or the pour moved; nothing written")
    others = sorted({n for n, lays, _p, _pri in kicad.zone_polys(a.file) if n != a.net and power._zone_layers(lays, a.layer)})
    cu.notes.append(f"pours on {a.layer}: " + (f"{', '.join(others)} whole with the bus, KiCad's fill with and without it"
                                              if others else "none of another net"))


def _pro_json(board: Path) -> dict:
    import json
    try:
        return json.loads(board.with_suffix(".kicad_pro").read_text())
    except (OSError, ValueError):
        return {}


def _default_class(board: Path) -> dict:
    return next((c for c in (_pro_json(board).get("net_settings") or {}).get("classes") or [] if c.get("name") == "Default"), {})


def _class_clearances(board: Path, nets) -> dict[str, float]:
    """Net name to its class's clearance, for every net a netclass pattern
    in the .kicad_pro puts in a class other than Default."""
    import fnmatch
    ns = _pro_json(board).get("net_settings") or {}
    by_name = {c.get("name"): float(c.get("clearance") or 0) for c in ns.get("classes") or []}
    pats = ns.get("netclass_patterns") or []
    out = {}
    for n in nets:
        cls = next((p["netclass"] for p in pats if fnmatch.fnmatchcase(n, p.get("pattern", ""))), None)
        if cls and cls != "Default" and by_name.get(cls):
            out[n] = by_name[cls]
    return out


def _hole_to_hole(board: Path) -> float:
    r = ((_pro_json(board).get("board") or {}).get("design_settings") or {}).get("rules") or {}
    return float(r.get("min_hole_to_hole") or 0.25)


def _sliver(board: Path) -> float:
    """The least copper KiCad passes between two same-net vias: Board
    Setup's minimum connection width or the pours' minimum width, the
    larger (pcb fanout and pcb via keep it)."""
    import json
    import re
    try:
        r = json.loads(board.with_suffix(".kicad_pro").read_text()).get("board", {}).get("design_settings", {}).get("rules", {})
    except (OSError, ValueError):
        r = {}
    try:
        zones = [float(v) for v in re.findall(r"\(min_thickness ([\d.]+)\)", board.read_text(encoding="utf-8", errors="replace"))]
    except OSError:
        zones = []
    return max([float(r.get("min_connection") or 0.127)] + zones)


def _drops(a) -> int:
    """pcb ground BOARD --drops: power.via(drops=True) on the board, the via
    from the Default net class and the stub at the net's class track width
    unless given, the clearance the board's, any pour read only as a fence."""
    from . import kicad, power
    dflt = _default_class(a.file)
    via = a.via or dflt.get("via_diameter") or 0.6
    drill = a.drill or dflt.get("via_drill") or 0.3
    # the stub a track like any other, at the net's class width (Default's when it has none):
    # not a fat stub: one as wide as the via or the pad reads as a blob in every picture
    floor = kicad.min_track_width(a.file) or 0.0
    min_w = 0.0 if a.width is not None else floor
    width = a.width if a.width is not None else max(floor, kicad.NetClasses(a.file).width(a.net))
    _keep(a.file, "ground")
    b = kicad.load(a.file)
    r = kicad.rules(a.file)
    if a.clearance is not None:
        r = type(r)(r.width, a.clearance, r.notes)
    edge = kicad.edge_clearance(a.file) or 0.0
    # a classed net's copper keeps its class clearance off a drop (hbridge: a stub 0.25 mm off MOTOR's +24V, 0.3)
    classes = _class_clearances(a.file, b.nets.values())
    cu = power.via(b, r, [a.net], via=via, width=width, pours=kicad.zone_polys(a.file), reach=1.0, fallback=1.5,
                   edge=edge, fp_clear=kicad.footprint_clearances(a.file), sliver=_sliver(a.file), drops=True,
                   classes=classes, min_width=min_w)
    out = a.o or a.file
    kicad.add_copper(a.file, out, cu, drill=drill, via=via, names=b.nets)
    print(f"  via {U.via(via, drill)}, stub {U.mil(width)} ({a.net}'s track width"
          + (", given" if a.width is not None else "") + f"), clearance {U.mil(r.clearance)}"
          + "".join(f", {n} {U.mil(c)}" for n, c in sorted(classes.items()) if c > r.clearance))
    for n in cu.notes:
        print(f"  {n}")
    print(f"  {len(cu.segments)} stub(s), {len(cu.vias)} via(s) written")
    print(out)
    _redraw(out, _load(out), f"ground --drops {a.net}")
    # last, loud, and the exit: a chip's ground pin with no via is a block with no ground, not a board to
    # grade (io-mcp23017's U1.10, its only VSS: refused and the chain carried on)
    for name, why in cu.failed:
        print(f"{a.net}: {name} has no drop: {why.replace('BOARD', str(a.file))}")
    if cu.failed:
        print(f"ground --drops FAILED: {len(cu.failed)} {a.net} pad(s) with no drop via; move a part named above "
              f"(pcb where {a.file} REF), then the drops again")
        return 1
    return 0


def _free_vias(a, via: float, drill: float) -> int:
    """pcb via BOARD NET --at X,Y ... and --stitch MM: freevia.py judges the spots, this lays them."""
    from . import freevia, kicad, power
    b = kicad.load(a.file)
    ids = {n: i for i, n in b.nets.items()}
    if len(a.nets) != 1 or a.nets[0] not in ids:
        raise SystemExit(f"via --at and --stitch take one net of the board, got {' '.join(a.nets)}")
    net = a.nets[0]
    clearance = a.clearance if a.clearance is not None else kicad.rules(a.file).clearance
    j = freevia.Judge(b, net, via, drill, clearance, _class_clearances(a.file, b.nets.values()),
                      edge=kicad.edge_clearance(a.file) or 0.0, hole_gap=_hole_to_hole(a.file), islands=kicad.fill_islands(a.file))
    if a.at:
        try:
            points = [tuple(float(v) for v in q.split(",")) for q in a.at]
            assert all(len(q) == 2 for q in points)
        except (ValueError, AssertionError):
            raise SystemExit("via --at takes X,Y points in the board frame (KiCad's Y negated): --at 9.2,-35.1 9.9,-35.1")
        spots, bad = freevia.at(j, points)
        if bad:
            raise SystemExit(f"refused, nothing laid: {len(bad)} of {len(points)} spot(s) do not take a {U.via(via, drill)} {net} via:\n"
                             + "\n".join(f"  {l}" for l in bad))
    else:
        spots = freevia.stitch(j, [(x, y) for x, y, *_ in b.outline], a.stitch)
    _keep(a.file, "via")
    out = a.o or a.file
    cu = power.Copper()
    cu.vias = [(x, y, ids[net]) for x, y in spots]
    kicad.add_copper(a.file, out, cu, drill=drill, via=via, names=b.nets)
    print(f"  {len(spots)} {net} via(s) {U.via(via, drill)} written" + (f", a {a.stitch:g} mm lattice, each where it fits" if not a.at else ""))
    print(out)
    _redraw(out, _load(out), f"via {net}")
    return 0


def _via(a) -> int:
    """pcb via: power.via on the board, the via size from the Default net
    class unless given, the pours read from the file."""
    import json
    from . import kicad, power
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("via is for a KiCad board")
    try:
        classes = json.loads(a.file.with_suffix(".kicad_pro").read_text()).get("net_settings", {}).get("classes") or []
    except (OSError, ValueError):
        classes = []
    dflt = next((c for c in classes if c.get("name") == "Default"), {})
    via = a.via or dflt.get("via_diameter")
    drill = a.drill or dflt.get("via_drill")
    if not via or not drill:
        via, drill = via or 0.6, drill or 0.3
        print(f"  no Default net class via in {a.file.with_suffix('.kicad_pro').name}: {U.via(via, drill)}")
    if getattr(a, "at", None) or getattr(a, "stitch", None):
        return _free_vias(a, via, drill)
    _keep(a.file, "via")
    b = kicad.load(a.file)
    r = kicad.rules(a.file)
    if a.clearance is not None:
        r = type(r)(r.width, a.clearance, r.notes)
    else:
        # a via of a classed net keeps that class's clearance from everything, not the Default's
        import fnmatch
        pats = json.loads(a.file.with_suffix(".kicad_pro").read_text()).get("net_settings", {}).get("netclass_patterns") or [] if classes else []
        by_name = {c.get("name"): c for c in classes}
        widest = r.clearance
        for n in a.nets:
            cls = next((p["netclass"] for p in pats if fnmatch.fnmatch(n, p.get("pattern", ""))), None)
            widest = max(widest, float(by_name.get(cls, {}).get("clearance") or 0))
        if widest > r.clearance:
            r = type(r)(r.width, widest, r.notes)
    edge = kicad.edge_clearance(a.file)
    if edge is None:
        edge = 0.0
        print(f"  no copper-to-edge clearance in {a.file.with_suffix('.kicad_pro').name}: vias keep the clearance off the edge")
    fp_clear = kicad.footprint_clearances(a.file)
    # a classed neighbour keeps its class clearance off the via, the larger of the two as KiCad holds it:
    # faders-b's GND via 0.164 mm off U2.5, VBUS_C's class 0.178, carried "clean (drc: 1 clearance)" to the end
    classes = _class_clearances(a.file, b.nets.values())
    pins = [n for n in a.nets if "." in n and n not in b.nets.values()]
    nets = [n for n in a.nets if n not in pins]
    floor = kicad.min_track_width(a.file) or 0.0
    min_w = 0.0 if a.width is not None else floor
    width = a.width if a.width is not None else max(floor, float(dflt.get("track_width") or 0.3))
    pours = kicad.zone_polys(a.file)
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="pcb-via-fill-"))
    fill_notes: list[str] = []

    def judge(cu_so_far, refused):
        """The refused ground pads on a filled scratch copy with the copper laid so far: the board is not refilled."""
        pre = tmp / f"pre{len(fill_notes)}" / a.file.name
        pre.parent.mkdir(parents=True)
        kicad.add_copper(a.file, pre, cu_so_far, drill=drill, via=via, names=b.nets)
        filled, why = kicad.filled_copy(pre, tmp / f"fill{len(fill_notes)}", pro=a.file.with_suffix(".kicad_pro"))
        fill_notes.append(why or "")
        if filled is None:
            return [], []
        return power.through_pour(kicad.load(filled), refused, kicad.fill_islands(filled))
    try:
        cu = power.via(b, r, nets, via=via, width=width, pours=pours, reach=a.reach, fallback=a.near, judge=judge,
                       edge=edge, fp_clear=fp_clear, sliver=_sliver(a.file), classes=classes,
                       leave=frozenset(getattr(a, "leave", None) or ()),
                       among=getattr(a, "among", None), min_width=min_w) if nets else power.Copper()      # pcb astar's bypass pins; pcb reroute's pads
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for why in fill_notes:
        if why:
            print(f"  no fill to judge the pour by ({why}): the ground pads with no room are refused without it")
    for pin in pins:                                     # REF.PIN: one via, nearest fit, with its stub
        one = power.via(b, r, [], via=via, width=width, pours=pours, reach=a.reach, fallback=a.near, only=pin,
                        edge=edge, fp_clear=fp_clear, sliver=_sliver(a.file), classes=classes,
                        prefer=(getattr(a, "prefer", None) or {}).get(pin), min_width=min_w)      # pcb astar's bypass caps
        cu.segments += one.segments
        cu.vias += one.vias
        cu.notes += [f"{pin}: {n}" for n in one.notes]
        cu.failed += one.failed
    out = a.o or a.file
    kicad.add_copper(a.file, out, cu, drill=drill, via=via, names=b.nets)
    print(f"  via {U.via(via, drill)}, stub {U.mil(width)} or the pad's narrow side"
          + (f" (never under the board's {U.mil(min_w)} minimum track)" if min_w else "") + f", clearance {U.mil(r.clearance)}"
          + (f", edge {U.mil(edge)}" if edge > r.clearance else "")
          + "".join(f", {ref} {U.mil(mm)} ({a.file.with_suffix('.kicad_dru').name})" for ref, mm in sorted(fp_clear.items())))
    for n in cu.notes:
        print(f"  {n}")
    print(f"  {len(cu.segments)} stub(s), {len(cu.vias)} via(s) written")
    print(out)
    if not getattr(a, "quiet", False):
        _redraw(out, _load(out), f"via {' '.join(a.nets)}")
    if cu.failed:                                        # a pad left without a via is a failure, said every run
        by_why: dict[str, list[str]] = {}
        for name, why in cu.failed:
            by_why.setdefault(why, []).append(name)
        for why, names in by_why.items():                # an island's pads share one line
            print(f"REFUSED {' '.join(names)}: {why.replace('BOARD', str(a.file))}")
        print(f"via: {len(cu.failed)} pad(s) left without a via; each line above names its fix"
              + ("" if a.strict else " (--strict exits 1 on it)"))
        if a.strict:
            return 1
    return 0


def _polarity(b, refs: list[str], gain: float = 1.0, unplaced: set[str] = frozenset()) -> list[str]:
    """A two-pin part put down the wrong way round: each pad's ratline to the
    nearest pad of its net on another part, against the same with the pads
    swapped; turning it 180 would cut the sum by `gain` mm or more. R5-R8 on
    the ADS1115 board had pad 1 facing the chip and pad 2 the header,
    typed in with a guessed angle; nothing said so until the route.
    A part in `unplaced` (still at the seed's spot) pulls no measurement:
    thermo run 2's first put measured J3 and J4 to their filters 40 mm off
    the board and said "rot 180 shortens 69.8 -> 67.1"."""
    out = []
    byref = {c.ref: c for c in b.components}
    others = [(c.ref, p) for c in b.components if c.ref not in unplaced for p in c.pads if p.net is not None and p.net >= 0]
    def near(x, y, net, ref):
        ds = [math.hypot(p.x - x, p.y - y) for r, p in others if r != ref and p.net == net]
        return min(ds) if ds else None
    for ref in refs:
        c = byref.get(ref)
        if c is None or len(c.pads) != 2:
            continue
        p, q = c.pads
        if p.net is None or q.net is None or p.net < 0 or q.net < 0 or p.net == q.net:
            continue
        a1, a2 = near(p.x, p.y, p.net, ref), near(q.x, q.y, q.net, ref)
        b1, b2 = near(q.x, q.y, p.net, ref), near(p.x, p.y, q.net, ref)
        if None in (a1, a2, b1, b2):
            continue
        if (a1 + a2) - (b1 + b2) >= gain:
            out.append(f"  POLARITY: {ref} pad {p.number} faces away from its net; rot {ref} 180 shortens its ratlines {a1 + a2:.1f} -> {b1 + b2:.1f} mm")
    return out


def _seed_poses(file: Path) -> dict:
    """REF -> the part as `pcb seed` dropped it (build/pcb/STEM.seeded copy), or {}."""
    seeded = _work(file) / f"{file.stem}.seeded{file.suffix}"
    try:
        return {c.ref: c for c in _load(seeded).components} if seeded.exists() else {}
    except Exception:
        return {}


def _unplaced(file: Path, b) -> set[str]:
    """The parts still where `pcb seed` dropped them (build/pcb/STEM.seeded copy): not placed yet."""
    seeded = _work(file) / f"{file.stem}.seeded{file.suffix}"
    if not seeded.exists():
        return set()
    try:
        was = {c.ref: (c.x, c.y, c.angle, c.side) for c in _load(seeded).components}
    except Exception:
        return set()
    # angles are radians, compared less whole turns: seed writes 270, KiCad saves the same part as -90,
    # and the raw compare took 15 of 25 seed-pile parts for placed (review board, 12/18)
    near = lambda p, q: (abs(p[0] - q[0]) < 1e-3 and abs(p[1] - q[1]) < 1e-3
                         and abs(math.remainder(p[2] - q[2], 2 * math.pi)) < 1e-3 and p[3] == q[3])
    return {c.ref for c in b.components if c.ref in was and near(was[c.ref], (c.x, c.y, c.angle, c.side))}


def _put_who(commands: str, blocks: dict) -> dict[str, str]:
    """REF -> the command of the line that moves it, as written (the last, when two do)."""
    from . import against, edit
    who = {}
    for raw in commands.split(";"):
        raw = raw.strip()
        if not raw:
            continue
        if against.is_against(raw):
            who[against.parse(raw)["pad"][0]] = raw
            continue
        for c in edit.expand(edit.parse(raw), blocks):
            if c[0] in ("put", "move", "rot", "side"):
                who[c[1]] = raw
    return who


def _put_gaps(commands: str, blocks: dict) -> tuple[str, dict[str, tuple[float, str | None]]]:
    """The line with `gap MIL` taken off each plain command, and REF -> (mm, anchor) for every
    part a command with a gap moves. A relative command's own gap word stays in it and names
    the gap to its anchor only (anchor its ref); a plain command's names it to every row (None).
    A tia copy: `C1.1 beside R1.1 gap 20` stood C1 50 mil off U1's pin tips, accepted."""
    from . import against, edit
    keep, named = [], {}
    for raw in commands.split(";"):
        if not raw.strip():
            continue
        if against.is_against(raw):
            cmd = against.parse(raw)
            if cmd["gap"] is not None:
                named[cmd["pad"][0]] = (cmd["gap"], cmd["anchor"][0])
            keep.append(raw.strip())
            continue
        m = re.search(r"\s+gap\s+(\S+)", raw)
        if m:
            try:
                mm = U.to_mm(m.group(1), "gap")
            except ValueError as e:
                raise SystemExit(f"cannot read {raw.strip()!r}: {e}; gap takes mil, `gap 30`")
            raw = raw[:m.start()] + raw[m.end():]
            for c in edit.expand(edit.parse(raw), blocks):
                if c[0] in ("put", "move", "rot", "side"):
                    named[c[1]] = (mm, None)
        keep.append(raw.strip())
    return "; ".join(keep), named


def _put_standoffs(b, moved: set, fresh: set, named: dict, landed: list, relative: dict | None = None,
                   before=None) -> list[tuple[str, str]]:
    """(REF, why) for each moved part with a pad inside the standoff of a row of pins
    (tuck.in_standoff), its own or another part's; a pair already refused as landing
    on each other is not said twice, a part still at its seed spot is no obstacle.
    `relative`: REF -> its anchor, for a part a relative command placed. A row not the
    anchor's is named as the row entered, and a `gap` on that command does not reach it:
    C2 against U3.1 inside J1's standoff was offered `gap` on U3, which cannot move it.
    `before`: the board as it stood before the line. A gap the line leaves no shorter than it was
    is not said: only a gap the move makes worse refuses it (faders: `move BLOCK` was refused
    over R1's gap to U2 inside the block, which a rigid move cannot change)."""
    relative = relative or {}
    from .tuck import in_standoff
    from .units import MIL
    out, seen = [], set()
    pairs = {frozenset(pr) for pr in landed}
    for ref in sorted(moved):
        c = b.component(ref)
        if c is None or ref in fresh:
            continue
        for o in b.components:
            pr = frozenset((ref, o.ref))
            if o.ref == ref or o.ref in fresh or pr in seen or pr in pairs:
                continue
            seen.add(pr)
            gaps = [named[r][0] for r, x in ((ref, o.ref), (o.ref, ref))
                    if r in named and r in moved and named[r][1] in (None, x)]
            w = in_standoff(c, o, min(gaps) if gaps else None)
            if w and before is not None:
                c0, o0 = before.component(ref), before.component(o.ref)
                w0 = in_standoff(c0, o0, min(gaps) if gaps else None) if c0 is not None and o0 is not None else None
                if w0 and w0[3] - w0[2] >= w[3] - w[2] - 1e-3:
                    continue                 # short already, and the line made it no shorter
            if w:
                owner, other, d, need, why = w
                third = other if owner == ref else owner
                if ref in relative and third != relative[ref]:
                    take = (f"the standoff entered is {third}'s row's, not {relative[ref]}'s: a `gap` on this command names the gap "
                            f"to {relative[ref]} only and does not apply to {third}'s row; move {ref} clear of it (another anchor "
                            f"or pose, `pcb where BOARD {ref}`), or --force")
                else:
                    take = f"`gap {math.floor(d / MIL * 10) / 10:g}` on the command takes it, or --force"
                out.append((ref, f"{other}'s pads {U.mil(d)} off {owner}'s pin tips, inside its {U.mil(need)} standoff ({why}); {take}"))
    return out


def _put_lines(a) -> int:
    """`pcb put BOARD --lines`: the circuit file's put lines replayed in order (putlines.py)."""
    from . import putlines
    from .power import circuit_file
    if a.commands:
        raise SystemExit("put --lines reads the circuit file's put lines; give the commands or --lines, not both")
    if isinstance(a.lines, str):
        # a file of put lines: a draft from pcb propose, a transcript curated by hand
        f = Path(a.lines)
        if not f.exists():
            raise SystemExit(f"--lines {f}: no such file")
        rules = putlines.from_file(f)
        if not rules:
            raise SystemExit(f"{f} has no put lines (`put ROOT` first, then the lines)")
        return putlines.replay(a.file, rules, _put, lambda f_: _keep(f_, "put"), no_look=not a.look, transcript=True)
    circ = circuit_file(a.file)
    if not circ:
        raise SystemExit(f"{a.file} has no circuit file beside it: --lines reads docs/NAME.txt's put lines")
    rules = putlines.records(circ)
    if not rules:
        raise SystemExit(f"{circ.name} has no put lines: `put ROOT` then the lines of build/pcb/{a.file.stem}.puts that stand (sch help-format)")
    return putlines.replay(a.file, rules, _put, lambda f: _keep(f, "put"), no_look=not a.look)


# A put draws nothing unless --look asks: its output is the checks' facts, the window each moved cluster
# stands in, and the `pcb look` line that draws that window (the next: line). The crop's sizes are --look's
PUT_LOOK_PX = 60.0      # px/mm at most: 0.1 mm is 6 px
PUT_LOOK_MIN = 40.0     # px/mm a crop of parts that fit keeps: 0.1 mm is 4 px, a pad's outline stroke plain
PUT_LOOK_WIDE = 1200    # px on the longest side, the sch MCP's WIDE: the crop comes back as drawn, not shrunk
PUT_LOOK_NEAR = 2.0     # mm: what comes this near a moved part (courtyard, pads, silk) is in its crop
PUT_LOOK_CROPS = 4      # crops a line draws at most, the MCP's MAX_PICTURES


def _put_crops(b, moved: set, anchors: dict) -> list[tuple[tuple[float, float, float, float], list[str]]]:
    """The windows a put line names, and --look draws: each moved part's box PUT_LOOK_NEAR out, with its
    relative anchor's box where both fit one crop, merged while the merged window still fits
    PUT_LOOK_WIDE at PUT_LOOK_MIN (30 mm); [(window, moved refs)], biggest cluster first."""
    span = PUT_LOOK_WIDE / PUT_LOOK_MIN
    fits = lambda w: max(w[2] - w[0], w[3] - w[1]) <= span
    union = lambda p, q: (min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3]))
    out = []
    for r in sorted(moved):
        c = b.component(r)
        if c is None:
            continue
        x0, y0, x1, y1 = c.bbox()
        w = (x0 - PUT_LOOK_NEAR, y0 - PUT_LOOK_NEAR, x1 + PUT_LOOK_NEAR, y1 + PUT_LOOK_NEAR)
        anc = b.component(anchors[r]) if r in anchors else None
        if anc is not None:
            ax0, ay0, ax1, ay1 = anc.bbox()
            wa = union(w, (ax0 - 0.5, ay0 - 0.5, ax1 + 0.5, ay1 + 0.5))
            if fits(wa):
                w = wa
        out.append([w, [r]])
    merged = True
    while merged:
        merged = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                u = union(out[i][0], out[j][0])
                if fits(u):
                    out[i] = [u, out[i][1] + out[j][1]]
                    del out[j]
                    merged = True
                    break
            if merged:
                break
    out.sort(key=lambda k: -len(k[1]))
    return [(tuple(w), refs) for w, refs in out]


def _put_px(w) -> float:
    """The scale a put window is drawn at: PUT_LOOK_PX px/mm, less where the window is wider than
    PUT_LOOK_WIDE at that."""
    return min(PUT_LOOK_PX, PUT_LOOK_WIDE / max(1e-6, w[2] - w[0], w[3] - w[1]))


def _put_win(w) -> str:
    """A put window as `pcb look` reads it: X,Y,W,H in mm."""
    return f"{w[0]:.2f},{w[1]:.2f},{w[2] - w[0]:.2f},{w[3] - w[1]:.2f}"


def _put_windows(b, out: Path, moved: set, anchors: dict) -> list[str]:
    """What a put line moved and where, in words: per cluster of moved parts (_put_crops) its window,
    and the parts that stand in it; PUT_LOOK_CROPS clusters, the rest named in one line. The
    `pcb look` line that draws each window comes back, for the next: line."""
    crops = _put_crops(b, {r for r in moved if b.component(r) is not None}, anchors)
    cmds = []
    for w, refs in crops[:PUT_LOOK_CROPS]:
        beside = sorted(c.ref for c in b.components if c.ref not in refs and not c.mounting and _meet_box(c.bbox(), w))
        cmd = look_cmd(out, _put_win(w), px=round(_put_px(w)))
        cmds.append(cmd)
        print(f"  moved {' '.join(refs)}: window {_put_win(w)} (X,Y,W,H mm), not drawn" + (f"; beside {' '.join(beside)}" if beside else ""))
    rest = [r for _w, refs in crops[PUT_LOOK_CROPS:] for r in refs]
    if rest:
        print(f"  moved too, past {PUT_LOOK_CROPS} windows: {' '.join(rest)}; pcb look {out} REF --margin 2 --px 40 draws one")
    return cmds


def _put_look(out: Path, moved: set, anchors: dict | None = None, forced: list | None = None) -> None:
    """The look `put --look` draws: close crops of what the line moved, the parts within
    PUT_LOOK_NEAR of them and a relative put's anchor, at a scale where a pad's outline and a 0.1 mm
    gap show (PUT_LOOK_MIN px/mm and more). One crop per cluster, PUT_LOOK_CROPS at most,
    tiles/look-put-N.png, each the plain picture (pcb look's, silk and all), its path printed with
    what it shows. What the tool knows beyond the picture is said in words under the path, not drawn
    on it (the author 12/15: "if the tool knows where to draw a circle it should say so in words"): a part
    written by --force although put would refuse it (`forced`, [(ref, why)]), and footprint outline
    silk on a pad (silktrim.find, what `pcb silk --trim` cuts) where a moved part's silk or pads are in
    it. Then the `pcb look` lines for the same crop another way."""
    from . import silktrim
    from .render import view
    t0 = time.monotonic()
    b = _load(out)
    t_load = time.monotonic() - t0
    moved = {r for r in moved if b.component(r) is not None}
    if not moved:
        return
    tiles = _work(out) / "tiles"
    tiles.mkdir(parents=True, exist_ok=True)
    for old in list(tiles.glob("look-put-*.svg")) + list(tiles.glob("look-put-*.png")):
        old.unlink()             # a line with fewer crops than the last leaves none of the last's behind
    crops = _put_crops(b, moved, anchors or {})
    # silk on a pad that this line's parts are party to: a moved part's outline on any pad, or any outline on a moved part's pad
    silk = []                    # (owner ref, REF.PAD it prints on)
    try:
        rep = silktrim.find(out) if out.suffix.lower() == ".kicad_pcb" else {}
    except Exception:            # the look never stops a written put
        rep = {}
    for ref, e in rep.items():
        for row in e["others"]:
            for t in sorted(row["tags"]):
                if ref in moved or t.split(".", 1)[0] in moved:
                    silk.append((ref, t))
    pad_at = {}
    for owner, t in silk:
        r_, num = t.split(".", 1)
        c = b.component(r_)
        p = next((p for p in (c.pads if c else []) if p.number == num), None)
        if p is not None:
            pad_at[(owner, t)] = (p.x, p.y)
    forced = list(forced or [])
    inside = lambda w, x, y: w[0] <= x <= w[2] and w[1] <= y <= w[3]
    conv = _rsvg()
    for n, (w, refs) in enumerate(crops[:PUT_LOOK_CROPS], 1):
        px = _put_px(w)
        beside = sorted(c.ref for c in b.components if c.ref not in refs and not c.mounting
                        and _meet_box(c.bbox(), w))
        said = [f"forced {ref}: {why}" for ref, why in forced if ref in refs and b.component(ref) is not None]
        on = {}
        for (owner, t), (x, y) in pad_at.items():
            if inside(w, x, y):
                on.setdefault(owner, []).append(t)
        said += [f"silk on a pad: {owner}'s outline on {', '.join(ts)}" for owner, ts in sorted(on.items())]
        title = f"{out.name}  put {n}/{min(len(crops), PUT_LOOK_CROPS)}: {' '.join(refs)}  {px:.0f} px/mm"
        t1 = time.monotonic()
        svg = to_svg(b, w, px, title, list(b.guesses))
        tile = tiles / f"look-put-{n}.svg"
        tile.write_text(svg)
        if conv:
            subprocess.run([conv, str(tile), "-o", str(tile.with_suffix(".png"))], check=False)
        print(tile.with_suffix(".png") if conv else tile)
        print(f"  look {n}: {' '.join(refs)} moved" + (f"; beside {' '.join(beside)}" if beside else "")
              + f"; {px:.0f} px/mm, {w[2] - w[0]:.1f} x {w[3] - w[1]:.1f} mm")
        for s_ in said:
            print(f"    {s_}")
        win = _put_win(w)
        # what a `pcb look` of this crop takes: the interpreter and imports (0.35 s measured), the load, the drawing
        lines = look_lines(b, out, win, w, view(), 0.35 + t_load + time.monotonic() - t1, px=round(px))
        print("\n".join("  " + l for l in (lines if n == 1 else lines[-1:])))
    rest = [r for _w, refs in crops[PUT_LOOK_CROPS:] for r in refs]
    if rest:
        print(f"  not drawn, past {PUT_LOOK_CROPS} crops: {' '.join(rest)}; pcb look {out} REF --margin 2 --px 40 draws one")
    if any(owner for owner, _t in silk):
        print(f"  silk on a pad, said above: move the part off the pad; pcb silk {out} --trim only for a part that cannot move")


def _meet_box(p, q) -> bool:
    return p[0] <= q[2] and q[0] <= p[2] and p[1] <= q[3] and q[1] <= p[3]


def _board_tile(out: Path) -> None:
    """The whole-board tile a `put --lines` replay draws at its end."""
    b = _load(out)
    clip, name = _window(b, None)
    px = min(10.0, 2000.0 / max(1e-6, clip[2] - clip[0]))
    tile = _work(out) / "tiles" / "look-board.svg"
    tile.parent.mkdir(parents=True, exist_ok=True)
    tile.write_text(to_svg(b, clip, px, f"{out.name}  board  {px:g} px/mm", list(b.guesses)))
    conv = _rsvg()
    if conv:
        subprocess.run([conv, str(tile), "-o", str(tile.with_suffix(".png"))], check=False)
        print(tile.with_suffix(".png"))


def _put(a) -> int:
    from . import against, edit
    if getattr(a, "lines", False):
        return _put_lines(a)
    if not a.commands:
        raise SystemExit("put needs its commands, or --lines for the circuit file's put lines")
    raw = a.commands                # as typed, for the transcript (putlines.append)
    data = _blocks(a.file)
    blocks = data.get("blocks", {})
    clr = board_clearance(a.file)
    # a line is all or nothing: every command checked against the line's end state, then
    # all written or none. Applying the commands that passed and refusing the rest left two parts
    # on each other until the next call (svf run 4's row 19 had asked for the partial apply)
    # `gap MIL` on a plain put or move names the standoff that part keeps; the
    # relative forms read their own gap word
    a.commands, named = _put_gaps(a.commands, blocks)
    who = _put_who(a.commands, blocks)
    # the relative forms, `C3.1 against U2.1 along, C3.2 toward U2.2` and `U2.1 beside J1.B7`,
    # become plain puts here (the LDO agents: both worked out centres from pad offsets by hand)
    # every command, plain or relative, goes through the legaliser (legal.py): a spot that lands
    # on something or inside a row's standoff becomes the nearest legal one, said with what bound it;
    # only a line no spot within REACH clears is refused
    b0 = _load(a.file)
    wall = None
    if b0.outline and not _placeholder(a.file, b0):
        xs = [pt[0] for pt in b0.outline]; ys = [pt[1] for pt in b0.outline]
        wall = (min(xs), min(ys), max(xs), max(ys))
    # a part the line sets a part against, and a replay's root, is placed whether or not it still stands at
    # the seed's spot: a draft's `R3.1 against J1.B5` beside a root that never moved landed R3 on U1
    held = {against.parse(r)["anchor"][0] for r in a.commands.split(";") if against.is_against(r)} | set(getattr(a, "held", ()) or ())
    a.commands, ag_refused, ag_said = against.resolve(b0, a.commands, False, _unplaced(a.file, b0) - held, clearance=clr, blocks=blocks,
                                                      before=_overlap_pairs(b0, clr), named=named, wall=wall, legalise_on=not a.force)
    cmds = edit.expand(edit.parse(a.commands), blocks)      # a refusal must come before the safety copy is taken
    kic = a.file.suffix.lower() == ".kicad_pcb"
    # the move is made on a trial copy first: a part landing on one that did not
    # move is refused before the board or its before-copy is touched (R15 inside
    # the jack's outline cost four rounds). A pair that already overlapped,
    # as seeded blocks do, is not held against a move
    b_before = _load(a.file)
    before = _overlap_pairs(b_before, clr)
    shorts_before = {h[:2] for h in _track_pad_hits(a.file, b_before)}
    trial = _work(a.file) / f"{a.file.stem}.put-trial{a.file.suffix}"
    commands = a.commands
    cmds = edit.expand(edit.parse(commands), blocks)
    from . import kicad
    moves = kicad.apply_moves(a.file, cmds, trial, blocks, b=b_before)
    # the line is checked once, at its end state: every moved part at its new
    # spot against every other part where the whole line leaves it. Thermo run
    # 2: R5 R6 R8 C6 R7 into each other's old spots refused in a cascade, R5
    # landing on SW1 and each of the rest then "on" a part that was to move
    b = _load(trial)
    moved = {m.ref for m in moves}
    # a pair that overlapped before is excused while one of it stays (a part eased off a seed pile),
    # not when the line sets both anew: the usb block's D1 and F1 overlapped at the seed,
    # `F1.1 beside J1.B4A9 end; D1.2 against F1.2` set both, D1's courtyard on F1's, and the line
    # was written. Both moved by one rigid move (a block) still stand as they stood
    before = {pr for pr in before if not (pr[0] in moved and pr[1] in moved) or _same_pose(b_before, b, *pr)}
    # a part still where seed dropped it is not placed yet: landing on it is no refusal (svf runs 3
    # and 4: J1 onto a fresh outline refused "J1 on R15", --force each time); it is said, to place next
    fresh = _unplaced(a.file, b) - held
    under = sorted({y if x in moved else x for x, y in put_lands_on(b, moved, before, clearance=clr)} & fresh)
    new = put_lands_on(b, moved, before, fresh, among=True, clearance=clr)
    # a `put` to a spot wholly off the outline is a typo, not a staging move (`move NAME DX DY` stages a
    # section off the board): Y is negative inside, and `put J1 5 21` went off the board without a word
    putted = {c[1] for c in edit.parse(commands) if c[0] == "put"}
    off = _off_outline(b, putted & moved)
    # a block staged alone, off any board, is laid out off the outline: the eye's moves there are
    # placement, not typos (on blocks laid out alone every put took --force)
    island = staged_off(a.file, b_before, b, off, putted, blocks)
    off = [r for r in off if r not in island]
    # every placement keeps the ruled standoff off a row of pins (100 mil off a fine
    # row, 60 off a coarse one, pad edge to pad edge): the day before, F1 went 0.8 mm off a USB-C's
    # pads by a plain put, because only the relative forms knew the gap
    near = _put_standoffs(b, moved, fresh, named, new, {r: against.parse(raw)["anchor"][0] for r, raw in who.items() if against.is_against(raw)},
                          before=b_before)
    if (new or off or ag_refused or near) and not a.force:
        said_refs = {r for raw, _why in ag_refused for r in (_put_who(raw, blocks) if not against.is_against(raw) else {against.parse(raw)["pad"][0]: raw})}
        cmd = lambda r: f"`{who.get(r, r)}`"
        lines = [f"`{raw}`: {why}" for raw, why in ag_refused]
        for x, y in new:
            if {x, y} & said_refs:
                continue
            by = " and ".join(dict.fromkeys(cmd(r) for r in (x, y) if r in moved))
            lines.append(f"{by}: {_overlap_said(b, x, y, moved, clr)}")
        lines += [f"{cmd(r)}: {line}" for r, line in zip(off, off_said(b, off))]
        lines += [f"{cmd(r)}: {line}" for r, line in near if r not in said_refs]
        bad = sorted(said_refs | {r_ for pr in new for r_ in pr if r_ in moved} | set(off) | {r for r, _l in near})
        trial.unlink()
        raise SystemExit("put refused, nothing moved: " + "; ".join(lines)
                         + f". Courtyards and pads (the clearance {U.mil(clr)}), and the standoff off a row of pins, not silk; `pcb look {a.file} {bad[0]}` shows what is in the way;"
                         " another spot for each, or --force writes the line anyway")
    if not a.o:
        _keep(a.file, "put")
    out = a.o or a.file
    kicad.move_parsed(trial, out)           # the trial's parse goes with it: the checks below read the written board unparsed
    if not getattr(a, "replay", False) and out.suffix.lower() == ".kicad_pcb":
        # written by doing: every accepted line, the block's transcript for its circuit file
        from . import putlines
        putlines.append(out, _work(out), raw, getattr(a, "nudge", False), a.force)
    for m in moves:
        bx, by, bd, bs = m.before; ax, ay, ad, as_ = m.after
        print(f"{m.ref:6} ({bx:8.3f}, {by:8.3f}) {bd:6.1f} deg {bs:6}  ->  ({ax:8.3f}, {ay:8.3f}) {ad:6.1f} deg {as_}")
    for line in ag_said:
        print(line)
    for r_, (mm_, anc_) in named.items():
        if anc_ is None and r_ in moved:
            # `move C1 0 0.5 gap 43.3` took the gap as C1's standoff and said nothing
            print(f"  {r_} keeps {U.mil(mm_)} off every row of pins, its own and the parts' it stands by: "
                  f"`gap` on a plain command names that part's standoff, in place of the ruled 100 or 60 mil")
    print(out)
    if a.force and (new or off or ag_refused or near):
        print("  --force: written although put would refuse it: " + "; ".join(
            [f"{raw}: {why}" for raw, why in ag_refused] + [_overlap_said(b, x, y, moved, clr) for x, y in new] + off_said(b, off)
            + [line for _r, line in near]))
    if under:
        print(f"  not placed yet, still at the seed's spot and now under a part put here: {' '.join(under)}; "
              f"`pcb where {out} {under[0]}` offers it a spot, `pcb propose {out} --block NAME` places the rest")
    # a carried stub can land across another net's pad: the carrier's
    # RESET_EN stub over U4's N/C pin went unseen until autoroute.
    # Reported, not dropped
    # the board as written is the trial this line was checked on, at its own path now: read once, not again
    import dataclasses
    b = dataclasses.replace(b, path=out)
    shorts = [line for net, pad, line in _track_pad_hits(out, b) if (net, pad) not in shorts_before]
    if shorts:
        print(f"  SHORT: {len(shorts)} track(s) moved onto another net's pad; strip each, then route the net again:")
        for line in shorts:
            print("    " + line.replace("pcb strip BOARD", f"pcb strip {out}"))
    # on a routed board: the connections of the moved parts' nets that copper joined and no longer does
    a.reopened = _reopened(b_before, b, moved) if kic else None
    if a.reopened:
        print(f"  the move opened copper that was joined, on {' '.join(a.reopened[1])}")
    found = placement_findings(b)
    if island or staged(out, b):
        # one line for the island, not an OFF BOARD line per part: off the outline is where it is laid out
        print("  staged block, off the outline")
        found = [f for f in found if not f.startswith("OFF BOARD:")]
    if getattr(a, "quiet_off", False):
        # a replay says OFF BOARD once, at its end, for the parts that end off (the slab's draft printed
        # every staged part after every line, though each was on the board by the last)
        found = [f for f in found if not f.startswith("OFF BOARD:")]
    for line in found:
        print(line)
    for line in frame_hint(b, moved, found):
        print(line)
    for line in _polarity(b, sorted(moved), unplaced=_unplaced(out, b)):
        print(line)
    if kic:
        # a part in a connector's legend band (route.legend_bands) is said, not refused
        from .route import in_bands, legend_bands
        bands = _bands_for(out, b, kicad._doc(out))
        for line in _legend_lines(b, bands, moved, out):
            print(line)
    anchors = {r: against.parse(raw)["anchor"][0] for r, raw in who.items() if against.is_against(raw)}
    if getattr(a, "look", False):
        # --look: the crops drawn in this run, their own lines under each
        a.windows = []
        forced = []
        if a.force:
            for raw, why in ag_refused:
                refs = [against.parse(raw)["pad"][0]] if against.is_against(raw) else list(_put_who(raw, blocks))
                forced += [(r, why) for r in refs if r in moved]
            forced += [(r, _overlap_said(b, x, y, moved, clr)) for x, y in new for r in (x, y) if r in moved]
            forced += [(r, line) for r, line in zip(off, off_said(b, off))]
            forced += [(r, line) for r, line in near]
        _put_look(out, moved, anchors, forced)
    elif not getattr(a, "quiet_off", False):
        # no picture: the window each moved cluster stands in and the line that draws it, said
        # (not per line of a replay, whose rows name what moved)
        a.windows = _put_windows(b, out, moved, anchors)
    return 0


def _reopened(before, after, moved: set) -> tuple[list[str], list[str]] | None:
    """A put on a routed board: (the moved parts, the nets) where a net on a moved part's pads has more
    open connections after the move than before it (render's ratlines over the copper), so its copper
    was joined and the move parted it. Only nets that carry a track and have no pour: a pour's net is
    joined by its fill, which the move does not refill. None on a board where no such net is worse (a
    board with no copper, a block moved whole with its copper)."""
    import collections
    from .render import _open_ratlines
    poured, tracked = {q.net for q in before.pours}, {t.net for t in before.traces}
    ids = {p.net for c in before.components if c.ref in moved for p in c.pads if p.net in tracked and p.net not in poured}
    if not ids:
        return None
    count = lambda b: collections.Counter(net for net, _p, _q in _open_ratlines(b, ids))
    c0, c1 = count(before), count(after)
    worse = sorted(n for n in ids if c1[n] > c0[n])
    if not worse:
        return None
    refs = sorted(c.ref for c in after.components if c.ref in moved and any(p.net in worse for p in c.pads))
    return refs, sorted(after.nets[n] for n in worse)


def _legend_lines(b, bands: list, moved: set, out) -> list[str]:
    """put's LEGEND lines, measured on the board after the whole line: a moved part standing in a
    connector's legend band, and how deep, and a moved connector's band over parts that did not move.
    svf run 5, row 23: C5-C7 named in J1's band after `move OUT 0 3; move J1 0 3.5` read as measured
    before J1's move; they were 0.53 mm in after it, 0.03 mm once J1 went back."""
    from .route import extent, in_bands
    def depth(c, bd) -> float:
        x0, y0, x1, y1 = extent(c)
        if bd.side in ("above", "below"):
            return min(y1, bd.box[3]) - max(y0, bd.box[1])
        return min(x1, bd.box[2]) - max(x0, bd.box[0])
    lines = []
    for ref in sorted(moved):
        c = b.component(ref)
        for bd in (in_bands(c, bands) if c is not None else []):
            lines.append(f"  LEGEND: {ref} stands {depth(c, bd):.2f} mm into {bd.ref}'s legend band ({bd.width:.1f} mm {bd.side}, where its pin names go); "
                         f"`pcb where {out} {ref}` offers spots outside it")
    for bd in bands:
        if bd.ref not in moved:
            continue
        over = sorted((c.ref for c in b.components if c.ref not in moved and bd in in_bands(c, [bd])),
                      key=lambda r: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", r)])
        if over:
            lines.append(f"  LEGEND: {bd.ref}'s legend band now covers {' '.join(over)}, which did not move "
                         f"({bd.width:.1f} mm {bd.side}); `pcb where {out} {over[0]}` offers spots outside it")
    return lines


def _preview(a, b) -> int:
    """One footprint at 0, 90, 180 and 270 degrees with its pin numbers
    and courtyard, and every side its body extends past the pads by a
    millimetre or more marked: the rotation every connector this
    session was placed at was computed from a pad table."""
    import copy
    from .route import extent
    from .tuck import _place
    c = b.component(a.what)
    if c is None:
        raise SystemExit(f"no component {a.what!r}")
    x0, y0, x1, y1 = extent(c)
    size = max(x1 - x0, y1 - y0) + 4.0
    show = copy.copy(b)
    show.components, show.traces, show.pours, show.shapes, show.outline = [], [], [], [], []
    show.silk_text, show.edge_loops, show.keepouts = [], [], []        # the board's own silk and edge are not this part's
    notes, marks = [], []
    xs, ys = [], []
    for k, deg in enumerate((0, 90, 180, 270)):
        d = _place(c, k * size + size / 2, 0.0, float(deg))
        d.ref = f"{c.ref} @{deg}"
        d.pads = [B.Pad(p.id, p.number, p.style, p.x, p.y, p.angle, p.side, -1, p.numbered) for p in d.pads]   # no net: no ratlines
        show.components.append(d)
        ex = extent(d)
        bx = (min(p.x - max(p.style.width, p.style.height) / 2 for p in d.pads), min(p.y - max(p.style.width, p.style.height) / 2 for p in d.pads),
              max(p.x + max(p.style.width, p.style.height) / 2 for p in d.pads), max(p.y + max(p.style.width, p.style.height) / 2 for p in d.pads))
        xs += [ex[0], ex[2]]; ys += [ex[1], ex[3]]
        over = {"west": bx[0] - ex[0], "south": bx[1] - ex[1], "east": ex[2] - bx[2], "north": ex[3] - bx[3]}
        notes.append(f"{deg} deg: body past the pads " + ", ".join(f"{side} {v:.1f}" for side, v in over.items()) + " mm; extent "
                     f"{ex[2] - ex[0]:.1f} x {ex[3] - ex[1]:.1f}")
        edges = {"west": (ex[0], ex[1], ex[0], ex[3]), "east": (ex[2], ex[1], ex[2], ex[3]), "south": (ex[0], ex[1], ex[2], ex[1]), "north": (ex[0], ex[3], ex[2], ex[3])}
        for side, v in over.items():
            if v >= 1.0:
                marks.append(("line", edges[side], f"{v:.1f}"))
    clip = (min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0)
    px = a.px or 20.0
    title = f"{b.path.name}  {c.ref} {c.pattern if c.pattern in b.patterns else ''} at 0, 90, 180, 270 deg (CCW, Y up)  {px:g} px/mm"
    svg = to_svg(show, clip, px, title, notes, marks=marks, show=("numbers", "courtyards"))
    out = a.o or (_work(a.file) / "tiles" / f"preview-{c.ref}.svg")
    _write_look(out, svg)
    print(f"  {title}; each turn named under it, its pad numbers and courtyard drawn, red: a side its body passes the pads by 1 mm or more")
    for n in notes:
        print(f"  {n}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pcb", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="what is in the file")
    p.add_argument("file", type=Path)
    p = sub.add_parser("fab", help="JLC's upload set from a board or panel: gerber zip (KiKit), assembly BOM and CPL from the footprints' LCSC numbers, KiCad's render with silk, and the order notes from the board's facts")
    p.add_argument("file", type=Path)
    p.add_argument("--unreviewed", action="store_true", help="order a board whose placement or copper the layout agent has not signed (pcb review, pcb review --copper)")
    p.add_argument("--unclean", action="store_true", help="make the set for a board KiCad's DRC does not pass (an unrouted pad, a DRC error); the order notes and UNREVIEWED.txt say so, and no upload line is printed")
    p.add_argument("--out", type=Path, default=None, help="default fab/ beside the design's kicad/ folder, or beside the board")
    p.add_argument("--dnp", default=None, metavar="REFS", help="parts to leave unfitted, comma list; on a panel J1 means every board's J1")
    p.add_argument("--sub", default=None, metavar="REF=PART", help="a part number swapped in the BOM, comma list: U1_FC3=AO3401A one part, U1_FC=AO3401A every U1 on the FC boards, U1=AO3401A every board\'s U1")
    p.add_argument("--sourced", default=None, metavar="REFS", help="parts JLC buys through global sourcing (DigiKey, Mouser): in the BOM and CPL by part number, the LCSC column empty; comma list")
    p.add_argument("--any-silk", dest="any_silk", action="store_true",
                   help="make the set with footprint silk on a pad (fab refuses it: move the part, or pcb silk BOARD --trim for one that cannot move). "
                        "The flag's old meaning, labels pcb silk had not set, retired 9/28 (the author places labels)")
    p = sub.add_parser("silk", help="the named reference labels placed beside their parts, 40 mil Helvetica; --pins, --name, --reface, --retext, --redraw")
    p.add_argument("file", type=Path)
    p.add_argument("refs", nargs="*", help="the labels to move; every other label stays where it is")
    p.add_argument("--all", action="store_true", help="every shown label on the board, then the name; pin names are --pins, run first on a dev board; on a board laid out by hand, only when asked")
    p.add_argument("--clear", action="store_true", help="with --pins REF ...: those headers' pin names taken off, nothing written; a header the step could not name whole")
    p.add_argument("--name", nargs="?", const="", default=None, metavar="TEXT",
                   help="the board's name on the front silk, off pads, courtyards, silk text and 0.5 mm in from "
                        "the edge, roomiest spot near the centre or the bottom edge; a rerun replaces it; no TEXT: the chip's MPN, else the design's name")
    p.add_argument("--pins", nargs="+", default=None, metavar="REF",
                   help="each pin's net name on the front silk beside its pad, 1.0 mm: a column's upright, a row's turned 90, "
                        "on the header's inner side, toward the parts (the outer side when the inner one runs off the board, or when parts "
                        "stand in the inner band and the outer side is clear for every pin: named whole, not half); a long "
                        "name abbreviated (+3V3 3V3, ALERT ALR), a Net-(J2-Pad1) takes the far end's pin name; a label on a name moves, "
                        "never the name; a rerun replaces. A pin with no clear spot fails the step: the pin, what blocks it, the band the "
                        "header needs (widest name + 0.3 mm) and what to move or how much wider. `all`: every J part")
    p.add_argument("--side", choices=("top", "bottom"), default="top",
                   help="with --pins: bottom writes the names on B.SilkS, mirrored, each spot judged against the back alone "
                        "(through and bottom pads, holes, bottom silk and courtyards, the edge), not the top's parts; "
                        "--clear --side bottom takes those off. Default top")
    p.add_argument("--trim", action="store_true",
                   help="every part's outline silk cut back 0.1 mm off each other part's pad mask opening (its own pads: only where it "
                        "prints on one, said as the library's fault), on the board only; nothing moves, labels and text untouched, "
                        "filled silk reported, not cut. --all runs it first. Runs alone")
    p.add_argument("--redraw", nargs="+", default=None, metavar="REF",
                   help="those parts' lines, circles, arcs and polygons on F.SilkS and F.Fab replaced by their library footprint's (the design's PARTS.pretty beside the board first); pads, texts, courtyard, model untouched. Front parts. Runs alone")
    p.add_argument("--retext", nargs=2, metavar=("OLD", "NEW"), default=None,
                   help="every free text (gr_text, any layer, either side) reading OLD exactly made to read NEW, same spot, turn, size and face; NEW \"\" takes it off. Runs alone")
    p.add_argument("--reface", action="store_true", help="every silk text but the reference labels (pin names, the name, free text) set in the face at its own size; nothing moves")
    p.add_argument("--size", type=float, default=None, help="the name's height, mm (default: the name already on the board's, else 1.27); a label is always 1.016 (40 mil)")
    p.add_argument("--at", nargs="+", default=None, metavar="REF X Y [DEG]",
                   help="one label centred at (X, Y), mm in pcb's frame (KiCad's Y negated), turned DEG; at --min-size when given, else 40 mil; reports what it touches there. The spot a person picked where the placer found none (the author 11/23, plotter U3, J4)")
    p.add_argument("--crowded", action="store_true",
                   help="the labels to move are every shown one not clear where it stands (on a pad, other silk, another text, the edge), "
                        "by the placer's own test; listed, with what each touches; with REFs, those too")
    p.add_argument("--keep-hidden", action="store_true",
                   help="a hidden label stays hidden and is never placed (a board whose part names are drawn elsewhere, client 9000UB2 "
                        "); without it every hidden label is shown again")
    p.add_argument("--min-size", type=float, default=None, metavar="MM",
                   help="a label with no spot at 1.016 mm tries 0.9 and so on down to MM (stroke scaled), then once more at MM up to "
                        "3 mm off its part; the last two passes take a row of one footprint's gaps, each label on its row's side; no nearest-clear-spot rescue after (it lands beside another part): what is left is listed with what blocks it, for room made by the parts named (0.8 mm, and further away where needed)")
    p.add_argument("--thickness", type=float, default=0.2, help="the name's stroke, mm, for KiCad's stroke font (default 0.2)")
    p.add_argument("--font", default=SILK_FONT, help="a TrueType/OpenType face KiCad finds on this machine (default Helvetica); a missing face refuses the step. NAME:bold is its bold cut")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("astar", help="the house router (astar-router): every open net routed, the pours refilled by KiCad, the DRC; a near pair that is not a short track and an exposed pad no via fits in are named and the route goes on (exit 6 with those findings)",
                       description=_attr("pcb.astar", "__doc__"),
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("args", nargs=argparse.REMAINDER, help="astar's own flags, passed as they are (`astar` alone lists them); --lay-first is pcb's: the near runs and the vias to the pours laid by pcb before the route")
    p = sub.add_parser("reroute", help="a routed board's nets lifted and routed again by astar, every other net kept: per net before and after, KiCad's DRC of the window touched, the pcb look line for it",
                       description=_attr("pcb.reroute", "__doc__"),
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("nets", nargs="*", help="nets by name or pattern ('SPI_*')")
    p.add_argument("--part", action="append", metavar="REF[,REF]", help="every net on these parts' pads")
    p.add_argument("--block", default=None, metavar="NAME", help="every net on the pads of this block's parts (pcb blocks BOARD)")
    p.add_argument("--ties", action="store_true", help="only the ties (astar ties BOARD): the copper at their pads comes off and is laid again, the rest of each net kept; with --part, those parts' ties")
    p.add_argument("--look", action="store_true", help="draw the picture of the window in the same run (without it, the pcb look line that draws it is printed)")
    p = sub.add_parser("shift", help="a routed board's parts moved with their copper, or named nets laid again, by astar's move: the least copper that closes the move is lifted and laid again (the copper at the moved pads first; more where that leaves a pad open); per net before and after, KiCad's DRC of the window touched, the pcb look line for it",
                       description=_attr("pcb.shift", "__doc__"),
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--part", action="append", metavar="REF[,REF]", help="the parts to move, as one")
    p.add_argument("--by", default=None, metavar="DX,DY", help="slid by DX, DY mm (the board frame, Y up)")
    p.add_argument("--to", default=None, metavar="X,Y[,DEG]", help="the first part to X, Y mm (the board frame, Y up) and to DEG; the others keep their places against it")
    p.add_argument("--turn", default=None, metavar="DEG", help="turned by DEG, counter-clockwise, about the middle of the parts' places or about --about")
    p.add_argument("--about", default=None, metavar="X,Y", help="the point a turn is about (the board frame, Y up)")
    p.add_argument("--again", action="append", metavar="NET|REF.PIN[,...]", help="nets to lay again, a pad for the copper at it; with no --part nothing moves")
    p.add_argument("--reach", default=None, metavar="MM", help="astar move's: a circle of that radius about each moved pad, where it was and where it is, is cut in place of the pad's own shape")
    p.add_argument("--laid-first", action="store_true", help="astar move's: asks for the nets the move is for to be laid first, what they run through lifted and routed again round them; astar keeps that board or the one routed without it, and says which")
    p.add_argument("--look", action="store_true", help="draw the picture of the window in the same run (without it, the pcb look line that draws it is printed)")
    for name, brief in (("scoot", "a part, or a stretch of one net's track, slid aside on a routed board with its copper kept joined, no other net touched, by astar's scoot"),
                        ("free", "pads a route left shut in: the copper near each lifted, whichever net's, and that patch routed again, by astar's free"),
                        ("guide", "one net laid from pad to pad through places named, in order, no other net touched, by astar's guide")):
        p = sub.add_parser(name, help=brief + "; per net before and after, KiCad's DRC of the window touched, the pcb look line for it",
                           description=_attr("pcb.scoot", name.upper() + "_HELP"), formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("file", type=Path)
        if name == "scoot":
            p.add_argument("--part", default=None, metavar="REF", help="the part to slide")
            p.add_argument("--net", default=None, metavar="NET", help="the net whose track slides, with --at")
            p.add_argument("--at", default=None, metavar="X,Y[@LAYER]", help="a place on that track, within 1 mm (the board frame, Y up)")
            p.add_argument("--by", required=True, metavar="DX,DY", help="slid by DX, DY mm (the board frame, Y up)")
            p.add_argument("--over", default=None, metavar="MM", help="how much of the track slides (2)")
            p.add_argument("--lead", default=None, metavar="MM", help="how far back a track held elsewhere is cut (twice the step, 1 at least)")
        elif name == "free":
            p.add_argument("--pin", action="append", metavar="REF.NUM[,...]", help="the pads to free; none: every pad the route left open")
            p.add_argument("--move", default=None, metavar="REF", help="a part slid first by --by, its pads freed where they were and where they are")
            p.add_argument("--by", default=None, metavar="DX,DY", help="with --move: mm (the board frame, Y up)")
            p.add_argument("--reach", default=None, metavar="MM", help="how far from the pad copper is lifted (2, then 3)")
        else:
            p.add_argument("--net", required=True, metavar="NET", help="the net to lay")
            p.add_argument("--from", dest="start", required=True, metavar="REF.NUM", help="the pad it starts at")
            p.add_argument("--to", dest="end", required=True, metavar="REF.NUM", help="the pad it ends at")
            p.add_argument("--through", action="append", required=True, metavar="X,Y[@LAYER]", help="the places it passes, in order (the board frame, Y up); several after one --through, or one each")
            p.add_argument("--within", default=None, metavar="MM", help="how near each place the track passes (0.5)")
            p.add_argument("--reach", default=None, metavar="MM", help="how far a place no track can come to may be moved (2)")
        p.add_argument("--look", action="store_true", help="draw the picture of the window in the same run (without it, the pcb look line that draws it is printed)")
    p = sub.add_parser("review", help="the look for a placement (or --copper, the routed board): the packet (picture, outline, `board NAME HASH`), or the layout drafter's report filed with --from FILE --drafter",
                       epilog=_attr("pcb.review", "LOOKS_HELP"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--from", dest="from_file", default=None, help="file the report (a file, or - for stdin) into build/pcb/review.txt; another hash is refused")
    p.add_argument("--fact", action="append", default=[], metavar="TEXT", help="a neutral fact the layout agent lacks, printed in the packet; repeatable; never a verdict. "
                        "\"ruling: TEXT\" is the builder's ruling on a finding, which the agent answers yes or no with the reason")
    p.add_argument("--copper", action="store_true", help="the copper look, after the route, the cold eye: the pictures, what the circuit is, the near pairs as routed, and the plain question (good: / worst:); no facts reach it; the placement is signed first. "
                        "A board of two or more blocks is looked at a block at a time and between the blocks: this lists the looks and their states")
    p.add_argument("--look", default=None, metavar="ID", help="with --copper: one look's packet, a block's (its id or the block's name) or the look between the blocks (between, between-r1c1)")
    p = sub.add_parser("accept", help="the author accepts the placement (or --copper) as it is, over the layout agent's open answer; his words are the record",
                       description="the author's own word on one look: the placement or copper reads signed, its look line saying he accepted it, when, "
                                   "and in what words, with the layout agent's answer kept above it. For this placement or copper only: a change "
                                   "goes back to the agent. Run it only when the author has said so about this board; --words quotes him. Refused on a "
                                   "look the agent has not made, and on a signed one.")
    p.add_argument("file", type=Path)
    p.add_argument("--copper", action="store_true", help="the copper look (default: the placement)")
    p.add_argument("--look", default=None, metavar="ID", help="with --copper on a board looked at by block: the one look he accepts (pcb review BOARD --copper lists them)")
    p.add_argument("--words", required=True, help="what the author said about this board, quoted")
    p.add_argument("--date", default=None, help="the day he said it, YYYY-MM-DD (default: today)")
    p = sub.add_parser("envelope", help="the board and each part's block as one solid STEP to 3D print: each part a plain block wrapped around it, as tall as the part",
                       description=_attr("pcb.envelope", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, help="a .kicad_pcb (KiCad exports it with its 3D models first), or a STEP assembly with a board body in it")
    p.add_argument("-o", type=Path, default=None, help="the STEP to write; default build/pcb/NAME-envelope.step")
    p.add_argument("--gap", type=float, default=2.54, metavar="MM", help="inside one part, a notch narrower than this is filled and pieces nearer than this are one block (default 2.54: a pin header's row is a bar); 0 keeps every piece as it is wrapped")
    p.add_argument("--flat", action="store_true", help="nothing under the board: the pins of through-hole parts left out, so it prints flat on its bottom face")
    p.add_argument("--body", default=None, help="a STEP assembly's board body by name, when it is not the one body named like pcb or board")
    p = sub.add_parser("render", help="KiCad's own render of a board through kicad-cli, silk text and all; default build/pcb/tiles/render-top.png")
    p.add_argument("file", type=Path)
    p.add_argument("--side", choices=("top", "bottom"), default="top")
    p.add_argument("-o", type=Path, default=None, help="the PNG to write; default build/pcb/tiles/render-SIDE.png")
    p.add_argument("--size", default="1400x1000", metavar="WxH", help="the picture in pixels, the whole board in frame; a big one is cropped for a close look")
    p.add_argument("--fitted", action="store_true", help="the DNP parts drawn without their 3D models: the board as assembled")
    p = sub.add_parser("repoint", help="a design folder onto the shared parts library (${PARTS_LIB}): board model lines ${KIPRJMOD}/PARTS.3dshapes -> ${PARTS_LIB}/PARTS.3dshapes, "
                       "each footprint and sheet Footprint field to its part's own (PARTS:<part>) where the shared PARTS.pretty has it, the fp row to ${PARTS_LIB}/PARTS.pretty "
                       "and a PARTS symbol row added (the design's own PARTS.kicad_sym kept); PARTS.pretty and PARTS.3dshapes deleted once every model resolves. "
                       "A local STEP missing from or unlike the shared one leaves the design unchanged. Refused while KiCad runs")
    p.add_argument("design", type=Path)
    p.add_argument("--dry-run", action="store_true", help="write nothing; the CSV (to stdout without --report): one row per change and per problem")
    p.add_argument("--report", type=Path, default=None, metavar="CSV", help="the rows as CSV: design, file, ref, old, new, class, action, problem")
    p.add_argument("--variants", type=Path, default=None, metavar="CSV",
                   help="the design-local variants (folder,ref,footprint): kept as PARTS-variants:<name> in the design's own PARTS-variants.pretty; "
                        "default pcb/pcb/repoint-variants.csv")
    p = sub.add_parser("package", help="a design made self-contained: every footprint and STEP its boards use copied from the shared library into kicad/PARTS.pretty "
                       "and kicad/PARTS.3dshapes, model lines and the fp row to ${KIPRJMOD}, proved with PARTS_LIB pointing nowhere; parts.lock says packaged. "
                       "PARTS.kicad_sym and the symbol table untouched")
    p.add_argument("design", type=Path)
    p.add_argument("--dry-run", action="store_true", help="say what would be copied and rewritten; write nothing")
    p = sub.add_parser("models", help="every footprint its 3D model from a map file (pcb/models.py says the format): stock ${KICAD10_3DMODEL_DIR} paths, "
                       "or STEPs copied into the project's 3d/ as ${KIPRJMOD}/3d/; only (model ...) lines change, on the board and in the project's library. "
                       "Plans without --write; refused while the KiCad window has the board with unsaved changes, and reverts a saved one")
    p.add_argument("file", type=Path)
    p.add_argument("map", type=Path, help="the map: FOOTPRINT|ref=A,B  MODEL|-  [offset X,Y,Z] [rotate X,Y,Z]  # why")
    p.add_argument("--write", action="store_true", help="write it; without, the plan only")
    p.add_argument("--socket", default="ipc:///tmp/kicad/api.sock", help="the KiCad 11 window's API socket")
    p = sub.add_parser("near", help="what is near a pad, part or point, the gaps in mil; does a via fit; what stands on a run")
    p.add_argument("file", type=Path)
    p.add_argument("what", help="REF.PIN, REF, or X,Y in the board frame (KiCad's Y negated)")
    p.add_argument("to", nargs="?", help="a second REF.PIN or X,Y: what a straight run between the two passes too close to")
    p.add_argument("--r", type=float, default=1.5, help="mm around the target to list (default 1.5)")
    p.add_argument("--layer", choices=LAYER_ARGS, default=None, help="only this layer (in1, in2 on a 4-layer board); default the target's own")
    p.add_argument("--via", type=U.arg("--via"), nargs="?", const=0.0, default=None, metavar="MIL",
                   help="on a pad: two or three spots a via fits beside it, outboard (away from its part's nearest neighbour), nearest first; "
                        "bare, the board's via (the Default net class's); MIL, that diameter (32, or 0.8128mm). On a point, the fit check's diameter "
                        "(default the project's min_via_diameter, else 23.6 mil, 0.6 mm)")
    p = sub.add_parser("egress", help="is each pin's own straight lane out open: clear, or blocked by what; exit 1 when a pin is blocked. Writes nothing",
                       description=_attr("pcb.egress", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("refs", nargs="*", help="only these parts (default every part with three pads or more)")
    p.add_argument("--json", action="store_true", help="the same as one plain JSON object")
    p = sub.add_parser("look", help="draw a window of the board", description=LOOK_DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("what", nargs="?", help="a refdes, or x,y,w,h in mm; default the whole board")
    p.add_argument("--px", type=float, default=None, help="pixels per mm (default: about 1600 px on the long side)")
    p.add_argument("--margin", type=float, default=None, help="mm around a part (default: the part's own size, at least 3)")
    p.add_argument("--blocks", action="store_true", help="each block (blocks.json) one colour, boxed and named: where a block is split up shows at a glance")
    p.add_argument("--nets", action="store_true", help="net colours, a key; ground grey, no ground ratlines")
    p.add_argument("--ground", action="store_true", help="ground grey, its ratlines dropped, the rest as plain")
    p.add_argument("--lit", default=None, metavar="NET,REF.PIN", help="those nets alone in colour, a pad meaning its net: tracks, vias, pads, ratlines and shown pours one strong "
                   "colour a net, each named in a key; everything else grey, a lit net's bottom copper under the top pale; with a window, --px, --show, --hide and --layer; in place of --nets")
    p.add_argument("--show", default="", metavar="A,B", help="put back what the default leaves out: " + ", ".join(n for n in VIEW if n not in VIEW_DEFAULT))
    p.add_argument("--hide", default="", metavar="A,B", help="take out what the default draws: " + ", ".join(VIEW_DEFAULT))
    p.add_argument("--egress", action="store_true", help="each pin's lane (pcb egress) from its tip: green clear, red blocked; the count printed")
    p.add_argument("--layer", choices=LAYER_ARGS, default=None,
                   help="that layer alone with its pours, the other side's pads and parts as grey ghosts, the silk ghosted, net names on tracks, board-frame mm ticks; "
                        "in1 and in2 are a 4-layer board's In1.Cu and In2.Cu, only through pads their own; --show and --hide on top of it")
    p.add_argument("-o", type=Path, default=None)
    p.add_argument("--preview", action="store_true", help="REF's footprint alone at 0/90/180/270 with pin numbers, courtyard, and the sides its body extends past the pads")
    p = sub.add_parser("outline", help="board outline from a STEP file")
    p.add_argument("step", type=Path, nargs="?")
    p.add_argument("--rect", type=float, nargs=2, metavar=("W", "H"), help="a plain W x H mm rectangle from (0, 0) instead of a STEP")
    p.add_argument("--round", type=float, default=None, metavar="R", help="round the outline's outer corners at R mm (each bounding-box corner where two straight edges meet square), on a rectangle or after a notch; --into the board")
    p.add_argument("--chamfer", default=None, metavar="LEGS|concentric",
                   help="cut the rectangle's four corners at 45 degrees: LEGS mm along each edge, or concentric: the leg from the corner "
                        "mounting holes so each hole is as far from the diagonal as from its edges, on the board side (inset x 0.586; 2.34 for a 4 mm inset). The style for a board on corner holes; --into the board")
    p.add_argument("--body", help="body name or volume number; default: the one body named like pcb/board")
    p.add_argument("--into", type=Path, help="the KiCad board (.kicad_pcb) whose outline changes; with a STEP and --body, the body's outline goes onto it, the STEP's X and Y kept as the board frame")
    p.add_argument("--tol", type=float, default=0.05, help="chord tolerance in mm for edges that are not lines or arcs")
    p.add_argument("-o", type=Path, default=None, help="output board; default: the --into board in place")
    p.add_argument("--grow", nargs=2, metavar=("SIDE", "MM"), default=None, help="a KiCad board's edge on one side (left, right, top, bottom) moved out by MM, nothing else; --into the board")
    p.add_argument("--fit", nargs="?", type=float, const=0.0, default=None, metavar="MARGIN",
                   help="one closed rectangle round every part's courtyard, MARGIN mm out (default 0), in place of every Edge.Cuts item; --into the board")
    p.add_argument("--snap", nargs="?", type=float, const=0.05, default=None, metavar="TOL", help="each Edge.Cuts line end within TOL mm (default 0.05) of another edge's end moved onto it; --into the board")
    p.add_argument("--slot", nargs=4, type=float, metavar=("X1", "Y1", "X2", "Y2"), default=None,
                   help="a routed slot through the board along X1,Y1 to X2,Y2 (board frame, Y up, mm), --width wide, round ends; --into the board")
    p.add_argument("--width", type=float, default=1.0, help="--slot: the slot's width, mm (default 1.0, a 1 mm router bit)")
    p.add_argument("--notch", nargs=3, metavar=("REF", "W", "D"), default=None,
                   help="a W x D mm notch into the straight edge nearest REF's origin, centred on it, for a mid-mount part whose body drops "
                        "into the board (the maker's land drawing gives W and D); --into the board")
    p.add_argument("--side", choices=("top", "bottom", "left", "right"), default=None,
                   help="--notch: the edge on that side of REF (board frame, Y up) instead of the nearest one: a part set far back from "
                        "the edge it opens out of may stand nearer another (a link board corner's USB-C, 30 mm in). A notch that reaches its "
                        "edge's end is a bite out of that corner")
    p.add_argument("--radius", type=float, default=0.5, help="--notch: the inner corners' radius, mm (default 0.5, a 1 mm router bit); --chamfer LEG with --notch cuts all four corners at 45 degrees instead, W still wall to wall (Micro J's keybed cutout: 38.227 11.53 --chamfer 2)")
    p.add_argument("--mouth", type=float, default=0.0, help="--notch: round the two outside corners too, where the walls meet the edge, at this radius, mm; W stays wall to wall (the eurorack power cutout: --radius 2 --mouth 2)")
    p.add_argument("--ears", nargs="+", metavar="SPEC", default=None,
                   help="a tab with a screw hole per SPEC on a rectangular board: SIDE (left, right, top, bottom) is a tab at each corner, "
                        "SIDE@POS one tab POS mm from the edge's lower or left end, SIDE@start / SIDE@end one flush with that corner; "
                        "+OUT on any of them lengthens the tab by OUT mm, or none to take every ear off again; --into the board")
    p.add_argument("--holes", nargs="+", metavar="CORNER", default=None,
                   help="a MountingHole inside each named corner (tl, tr, bl, br, or all) of a rectangular board, --inset mm from both edges, or none to take them off; for a board that takes a push, else --ears (process.md 6); --into the board")
    p.add_argument("--hole-at", nargs="+", type=float, metavar="X", default=None,
                   help="a MountingHole at each X Y pair (board frame, Y up, mm) on a board of any shape, for an enclosure's posts; --screw sizes it; --holes none takes them off; --into the board")
    p.add_argument("--inset", type=float, default=4.0, help="--holes: the hole centre this far from each of its two edges, mm (default 4)")
    p.add_argument("--screw", default="M3", choices=["M2", "M2.5", "M3", "M4"],
                   help="hole and tab: M2 2.2/3.8, M2.5 2.7/4.5, M3 3.2/5.5 (Keys Mini's), M4 4.3/7.0 mm; default M3")
    p = sub.add_parser("seed", help="a board from a KiCad sheet (NAME.kicad_sch); a KiCad board\'s Default class is the widest that leaves its finest-pitch pins (5 / 5 mil at a 0.4 mm QFN) unless the circuit file says one, refused when too wide")
    p.add_argument("sheet", type=Path, metavar="SHEET", help="NAME.kicad_sch from sch build")
    p.add_argument("--layout", type=Path, default=None, help="NAME.layout.json; default the design's, from sch build")
    p.add_argument("--islands", action="store_true", help="the old seed: each block shrunk and relaxed into its own island, islands in a row")
    p.add_argument("--over", action="store_true", help="seed over a board that already has copper; the old one is kept as before-seed")
    p.add_argument("--open", action="store_true", help="seed a sheet the drafter has not signed, or a kicad/ sheet older than the staged build/sch one (refused without it); the open tiles are written to seeded-open.txt beside the board")
    p.add_argument("-o", type=Path, default=None, help="output board; default NAME.kicad_pcb beside the sheet")
    p = sub.add_parser("pull", help="the open KiCad 11 editor against the board file: what differs, the selection")
    p.add_argument("file", type=Path, metavar="BOARD", help="the KiCad board the editor has open")
    p.add_argument("--live", action="store_true", help="read the open KiCad 11 editor against BOARD, every kind: what differs, the selection; writes nothing without --write")
    p.add_argument("--write", action="store_true", help="with --live: take the window's items into BOARD by the house writer, its own format kept")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("put", help="move placed parts by command", description=_attr("pcb.edit", "__doc__"),
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("commands", nargs="?", default=None, help='"put REF X Y [DEG] [top|bottom]; move REF DX DY; rot REF DEG; side REF top|bottom; C3.1 against U2.1 [along] [gap MIL][, C3.2 toward U2.2|up|down|left|right]; R3.1 beside U2.3 [end] [gap MIL][, R3.2 toward ...]"; '
                        'parts stand 100 mil off a fine-pitch row (under 1 mm pitch, more than 4 pins) and 60 mil off a coarse one, pad edge to pad edge, every placement; `gap MIL` on a command overrides')
    p.add_argument("-o", type=Path, default=None, help="output file; default: edit in place")
    p.add_argument("--force", action="store_true", help="write a line put refuses: a part's courtyard or pads on another's where the whole line leaves them")
    p.add_argument("--nudge", action="store_true", help="a no-op kept for old lines: every spot is already the nearest legal one (the legaliser)")
    p.add_argument("--look", action="store_true", help="draw what the line moved in the same run: close crops (build/pcb/tiles/look-put-N.png), with the lines only the picture's "
                   "work gives (footprint outline silk on a pad, the open connections in the crop); with --lines, the whole-board tile at the replay's end. "
                   "Without it put draws nothing and names each window and its `pcb look` line")
    p.add_argument("--no-look", action="store_true", help="the default, kept for old lines: no picture")
    p.add_argument("--lines", nargs="?", const=True, default=False, metavar="FILE",
                   help="no commands: the circuit file's put lines replayed in order, the block's record "
                   "(`put ROOT` first, the root standing where it stands); a line all or nothing, the first refused one stops it, named. "
                   "FILE: that file's put lines instead (a draft pcb propose wrote, build/pcb/BOARD.propose-ROOT-1.txt)")
    p = sub.add_parser("propose", help="two or three drafts of a block's placement as put lines, an exact search on the shared score; draft 1 taken onto the board (--no-take: nothing moves)",
                       description=_attr("pcb.propose", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("root", nargs="?", default=None, help="the part the block stands on; it stays where it stands (with --block, its root by default). Without --block every part is drafted about it, other blocks' placed parts too, but for another block's placed connector, held where it stands; --block NAME holds every part outside NAME")
    p.add_argument("--hold", nargs="*", default=[], metavar="REF", help="parts held where they stand too (anchors placed by hand)")
    p.add_argument("--block", default=None, metavar="NAME", help="only that block's parts, about its root (its `tuck` part, else the part its lines name most); every other placed part held")
    p.add_argument("--blocks", action="store_true", help="every block in turn, each about its root where the hand or the step before left it: a draft file per block, one picture")
    p.add_argument("--drafts", type=int, default=3, help="how many drafts (default 3)")
    p.add_argument("--cap", type=float, default=None, help="an experiment's time cap in seconds: at the cap the best found so far is written, said; none by default, the search runs to the end and prints its time (a partial answer called done is worse than a slow one)")
    p.add_argument("--gap", type=U.arg("--gap"), default=None, metavar="MIL",
                   help="the row stage's distance, mil: every satellite stood that far off its row (the lines carry it as `gap`); a row's standoff holds below it")
    p.add_argument("--no-look", action="store_true", help="no pictures")
    p.add_argument("--no-take", action="store_true", help="the drafts only: draft 1 is not put onto the board, nothing moves")
    p = sub.add_parser("ground", help="a via beside every surface-mount ground pad, a ground pour per layer; --drops: a block's drop via tied to every ground pad (KiCad)")
    p.add_argument("file", type=Path)
    p.add_argument("--net", default="GND")
    p.add_argument("--via", type=U.arg("--via"), default=None, metavar="MIL", help="via diameter, mil (default 32; --drops: the Default net class's)")
    p.add_argument("--drill", type=U.arg("--drill"), default=None, metavar="MIL", help="via hole, mil (default 16; --drops: the Default net class's)")
    p.add_argument("--width", type=U.arg("--width"), default=None, metavar="MIL", help="--drops: the stub, mil, at most the pad's narrow side (default the net's class track width, the Default class's when it has none: a track, not a blob); else unused, a ground via takes no track")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=None, metavar="MIL", help="mil (default 7.9, 0.2 mm; --drops: the board's, pcb rules)")
    p.add_argument("--stitch", action="store_true", help="a routed board: the vias only, no pour, no track; a spot in another net's pour is refused and a pad with no room passed over")
    p.add_argument("--drops", action="store_true", help="a block laid out alone: a via per ground knot, ground pads within 3 mm of each other sharing one, "
                   "each pad tied by its own stub on its layer, the stub at track width; a pad alone its own via at pcb near PAD --via's first spot "
                   "straight out along the pad's axis; never under a part's body nor in a pad, nor walling another pin's lane out (pcb egress); "
                   "no pour, the host's does the rest. pcb cleanup keeps them")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("via", help="a via to its pour beside every surface pad of each net, by a straight stub, after pcb pour --add and before routing; REF.PIN: one pad, nearest fit (KiCad)",
                       description=_attr("pcb.power", "via.__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("nets", nargs="+", metavar="NET|REF.PIN", help="nets with a pour somewhere on the board (GND +3V3 ...), or one pad (U11.47): its via at the nearest spot that fits")
    p.add_argument("--via", type=U.arg("--via"), default=None, metavar="MIL", help="via diameter, mil; default the Default net class's (32)")
    p.add_argument("--drill", type=U.arg("--drill"), default=None, metavar="MIL", help="via hole, mil; default the Default net class's (16)")
    p.add_argument("--width", type=U.arg("--width"), default=None, metavar="MIL", help="the stub, mil, at most the pad's narrow side; default the Default net class's track")
    p.add_argument("--reach", type=float, default=1.0, help="mm past the pad's end the axis spots go (default 1)")
    p.add_argument("--near", type=float, default=1.5, help="a pad the axes leave without a spot takes the nearest within this many mm, its stub at any angle (default 1.5; REF.PIN at least 3); existing copper serves a pad only to a via within this distance")
    p.add_argument("--at", nargs="+", default=None, metavar="X,Y", help="one net's vias at these points, board frame (KiCad's Y negated), no pad and no stub: each on the net's own copper on two layers and clear of the rest, or none is laid and the nearest that fits is named")
    p.add_argument("--stitch", type=float, default=None, metavar="MM", help="one net's vias in a lattice this far apart over the whole board, each where it fits: broad stitching, wanted rarely")
    p.add_argument("--strict", action="store_true", help="exit 1 when a pad is left without a via; each is named with its fix either way")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=None, metavar="MIL", help="mil; default the board's (pcb rules)")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("widths", help="track length per net and per width; a classed net under its class width flagged thin. Writes nothing without --set")
    p.add_argument("file", type=Path)
    p.add_argument("nets", nargs="*", metavar="NET", help="default: every net in a class other than Default, and every net with a track wider than the Default width")
    p.add_argument("--set", type=U.arg("--set"), default=None, metavar="MIL", help="write this width (mil) on the segment under each --at point instead of reporting")
    p.add_argument("--at", nargs="+", default=None, metavar="X,Y", help="points in the board frame (KiCad's Y negated), one segment each; a point on a joint takes both")
    p.add_argument("-o", type=Path, default=None, help="where --set writes; default in place")
    p = sub.add_parser("heat", help="the steady temperature rise from each part's watts: mean, max, each part's junction, a map. Writes nothing",
                       description=_attr("pcb.heat", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("loads", type=Path, help="the load table: REF [REF ...] WATTS [psi=K/W] per line, [name] per case")
    p.add_argument("--case", nargs="+", default=None, metavar="NAME", help="only these cases; default every one in the file")
    p.add_argument("--h", type=float, default=12.0, help="W/m2K per exposed face: still air ~7 plus radiation ~5 near 60 C (default 12); a fan makes it 25-50")
    p.add_argument("--cover", default="60,90", metavar="OUTER,INNER", help="copper coverage in %%, outer and inner layers (default 60,90: traces cut the outer pours)")
    p.add_argument("--shade", action="append", default=None, metavar="REF|X,Y,W,H[,top]",
                   help="a face that loses nothing: REF, the face that part sits on under its courtyard; or a rectangle, board frame like look's window, "
                        "the bottom face unless ,top; repeatable")
    p.add_argument("--psi", type=float, default=20.0, help="psiJB for a part whose line gives none, K/W (default 20)")
    p.add_argument("--grid", type=float, default=1.0, help="cell size, mm (default 1)")
    p.add_argument("--min", type=float, default=0.3, help="list and draw the parts at this many W and more (default 0.3)")
    p.add_argument("-o", type=Path, default=None, help="the picture; default build/pcb/tiles/heat-BOARD-CASE.svg (+ .png), one per case")
    p = sub.add_parser("current", help="current through the copper from one pad to another, DC and at --freq: the drop, the loop area, the loop L (the copper's and the whole loop's with the parts), a map. Writes nothing to the board",
                       description=_attr("pcb.current", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    __import__("pcb.current", fromlist=["x"]).add_args(p)
    p = sub.add_parser("coupling", help="every current path on the board against every other, across frequency: the page, the listeners against their stated limits, the strongest couplings; two runs side by side. Writes nothing to the board",
                       description=_attr("pcb.coupling", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    __import__("pcb.coupling", fromlist=["x"]).add_args(p)
    p = sub.add_parser("thermal", help="open vias in each part's exposed pad, laid before the route, and the pad's paste cut into windows clear of them, so no solder wicks down their barrels (KiCad). The pad's net is any net; a pour of another net is in no via's way. A via within the board's clearance of another net's pad, track or via is dropped and the rest laid; a pad no via fits in is named, gets none, and the verb exits 1; an exposed pad on no net is refused: it stays bare. With no --grid, --pitch, --via or --drill each pad takes what its paste has room for: four 0.6 mm vias in a box; one at the centre where four would leave the pad under 30 %% of its paste; one of the Default class's via where that is smaller and one of 0.6 mm still would; none, the pad named, where no via leaves the paste its 30 %%. A flag given lays that box and via in every pad named")
    p.add_argument("file", type=Path)
    p.add_argument("refs", nargs="+", metavar="REF")
    p.add_argument("--grid", type=int, default=None, help="vias per side of the box; 1 is one at the centre (2 is four). An exposed pad in pieces (an ESP32 module's nine squares) gets one via per piece, 1 the middle piece. Default, with no --grid, --pitch, --via or --drill: chosen per pad by the paste left")
    p.add_argument("--pitch", type=float, default=None, help="mm between vias (default: the box as wide as the pad holds, each via's ring at its edge, 2.5 mm at most, so the paste has the middle)")
    p.add_argument("--paste-gap", type=float, default=0.15, metavar="MM",
                   help="mm from each via's copper to the nearest paste window (default 0.15); the windows together cover at most 70 %% of the pad")
    p.set_defaults(width=0.3, clearance=0.2, net=None)
    p.add_argument("--via", type=U.arg("--via"), default=None, metavar="MIL", help="via diameter, mil (23.6, 0.6 mm, JLC's no-surcharge via, where another flag is given and this is not; with none given, chosen per pad)")
    p.add_argument("--drill", type=U.arg("--drill"), default=None, metavar="MIL", help="via hole, mil (11.8, 0.3 mm, where another flag is given and this is not)")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("bus", help="a supply as one bus, the bottom unless --layer, with a drop and a via per pin (KiCad)")
    p.add_argument("file", type=Path)
    p.add_argument("net")
    p.add_argument("--y", type=float, default=None, help="the bus row, mm, Y up, one straight run: refused, naming the blocker at X,Y, where it or its copper comes near another net; default: every whole mm of the board is tried and the clear one reaching the most pads is laid")
    p.add_argument("--pins", default=None, help="only these pads: REF or REF.PIN, comma list (C19,C20,C21); for a bus on a routed board")
    p.add_argument("--x", default=None, metavar="X0,X1", help="only pads between these x, mm")
    p.add_argument("--join", nargs="+", default=None, metavar="X,Y",
                   help="points on this net's existing copper (a via, a track end), board frame Y up: a straight drop on the bus's layer from the bus to each")
    p.add_argument("--layer", default="B.Cu", metavar="LAYER",
                   help="the bus's copper layer: B.Cu (default), F.Cu, In1.Cu ...; a pad on it drops with no via. Before it writes, KiCad fills "
                        "the board's pours with the bus and without: a bus that splits another net's pour on that layer, or cuts a pad off it, is refused, named")
    p.add_argument("--amps", type=float, default=None,
                   help="the net's current, A: the bus as wide as IPC-2221 says for a 10 C rise on this layer's copper (outer or inner, the stackup's weight)")
    p.add_argument("--via", type=U.arg("--via"), default=0.6, metavar="MIL", help="via diameter, mil (default 24)")
    p.add_argument("--drill", type=U.arg("--drill"), default=0.3, metavar="MIL", help="via hole, mil (default 12)")
    p.add_argument("--width", type=U.arg("--width"), default=None, metavar="MIL",
                   help="bus and drop width, mil; default: --amps by IPC-2221, else the net's class where wider than Default, else 19.7 (0.5 mm)")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=0.2, metavar="MIL", help="mil (default 7.9, 0.2 mm)")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("blocks", help="the block map: a KiCad board's groups, read back into build/pcb/blocks.json")
    p.add_argument("file", type=Path)
    p.add_argument("--group", nargs="+", metavar="NAME_THEN_REFS",
                   help="NAME REF ...: those parts as one group on the board, a section to lay out alone and move in whole")
    p = sub.add_parser("rules", help="the design rules template into the project beside the board (pcb/rules), then the DRC under it")
    p.add_argument("file", type=Path)
    p.add_argument("--template", default="jlc-2layer", help="a name in ~/tools/pcb/rules or a path to a .json (default jlc-2layer)")
    p.add_argument("--list", action="store_true", help="the templates there, with what each is")
    p.add_argument("--no-drc", action="store_true")
    p.add_argument("--part", nargs=2, default=None, metavar=("REF", "MM"),
                   help="only one part's own clearance into BOARD.kicad_dru (rule \"REF escape\", memberOfFootprint), again replaces it; no template")
    p = sub.add_parser("odd", help="the places where a routed board's copper is drawn strangely, counted by kind, each with its net, layer and X,Y. Writes nothing, exit 0",
                       description=_attr("pcb.odd", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--kind", default=None, metavar="K", help="every place of one kind (a name from the list above), or all")
    p.add_argument("--against", type=Path, default=None, metavar="OTHER", help="a second board: the counts of both side by side, a row per kind")
    p.add_argument("--net", default=None, metavar="GLOB", help="only the nets this glob names")
    p.add_argument("--json", action="store_true", help="the same as one plain JSON object, every place in it")
    p = sub.add_parser("gaps", help="every place copper stands closer to copper than the board's minimum clearance without touching, whatever the nets; exit 1 when there is one. Writes nothing",
                       description=_attr("pcb.gaps", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--min", type=float, default=None, metavar="MM", help="the minimum, mm, in place of the project's min_clearance")
    p.add_argument("--layer", action="append", default=None, metavar="L", help="only this copper layer (F.Cu, In1.Cu, B.Cu); again for more")
    p.add_argument("--all", action="store_true", help="every place, not the narrowest 5")
    p.add_argument("--project", type=Path, default=None, help="a NAME.kicad_pro whose min_clearance applies: for a board saved away from its project")
    p.add_argument("--json", action="store_true", help="the same as one plain JSON object, every place in it")
    p = sub.add_parser("nets", help="which nets the copper carries right: complete, incomplete, shorted, dangling or unrouted, per net",
                       description=_attr("pcb.netcheck", "__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("-o", type=Path, default=None, help="also write the verdicts as JSON")
    p.add_argument("--renet", action="store_true", help="copper whose island reaches pads of one net takes that net (the names an update left behind); saves the board")
    p.add_argument("--since", type=Path, default=None, metavar="BEFORE",
                   help="judge FILE as one route step's output: a short, or a net complete in BEFORE and not in FILE, fails it (exit 1)")
    p.add_argument("--final", action="store_true", help="the finished board: any net not complete fails")
    p.add_argument("--block", action="store_true", help="with --final: a block laid out alone, its ground joined by its drop vias and the host's pour, "
                   "so a ground net apart between drops does not fail")
    p.add_argument("--step", default=None, help="the step's name in the one line printed")
    p.add_argument("--placement", type=Path, default=None, metavar="BOARD",
                   help="on a failure, the board the placement finding's pcb where and pcb put lines name (the placed board); default FILE")
    p = sub.add_parser("refill", help="KiCad fills every pour and saves the board filled; each pour's pieces, one filled to nothing named (exit 1)")
    p.add_argument("file", type=Path)
    p.add_argument("--force", action="store_true", help="fill the file though KiCad has the board open (its next save writes its own fills back)")
    p = sub.add_parser("drc", help="KiCad's DRC: errors by kind, clearance and short findings in full, unrouted as one count; then the count of copper gaps under the board's minimum, any nets, reported")
    p.add_argument("file", type=Path)
    p.add_argument("--parity", action="store_true", help="schematic parity too (the seed's check)")
    p.add_argument("--refill", action="store_true", help="fill the pours first and save the board filled (the default; kept for old command lines)")
    p.add_argument("--no-refill", action="store_true", help="judge the pours as saved, the fills as they are on disk (stale after a move or a route)")
    p.add_argument("--all", action="store_true", help="quote every finding, not only clearance, shorts and dangling tracks")
    p.add_argument("--silk", action="store_true", help="the silk checks only, on even where the project ignores them (the house projects do): "
                   "silk_overlap, silk_over_copper and silk_edge_clearance counted, the reference labels' findings apart and quoted; writes nothing")
    p.add_argument("-o", type=Path, default=None, help="also write the report as JSON")
    p.add_argument("--project", type=Path, default=None,
                   help="a NAME.kicad_pro whose severities apply: for a board saved away from its project, such as a scratch copy (the refill fills that copy only)")
    p.add_argument("--ground-stub", type=float, default=1.5,
                   help="mm: a ground run this short is a pad-to-via stub and is not counted as traced (default 1.5)")
    p = sub.add_parser("update", help="the sheet's changes onto the KiCad board beside it; placed parts and tracks untouched; refuses a Default class the finest-pitch pins cannot take (pads the clearance apart, a track straight off a pad), naming the part, its pitch and the class that fits; a board with routed copper is warned and goes on")
    p.add_argument("sheet", type=Path, help="NAME.kicad_sch, promoted; the board is NAME.kicad_pcb beside it")
    p.add_argument("--board", type=Path, default=None, help="another board to update; default NAME.kicad_pcb beside the sheet")
    p.add_argument("--remove", action="store_true", help="take off the board the parts the sheet no longer has, and the tracks left dangling")
    p.add_argument("--swap", nargs="*", default=None, metavar="REF",
                   help="a part whose footprint changed, by name or redrawn under the same name: the new one where the old one stood, same turn and side, "
                        "its pads on the old pads when a shift puts them there (a re-origined library footprint), tracks untouched; "
                        "the board's pad overrides carried. With refs, only those parts (--swap J1 RV2); alone, every one")
    p.add_argument("--open", action="store_true", help="update from a promoted sheet sch did not sign (sch tidy's hand-over, a save by hand), its open tiles printed; implied when seeded-open.txt is beside the board (pcb seed --open). Never carries a change whose touched tiles are open")
    p = sub.add_parser("pour", help="a new pour for one net, a plane or a region (ground and every rail, before pcb via and the route); or a named pour refit to the board outline's rectangle")
    p.add_argument("file", type=Path)
    p.add_argument("--fit", default=None, metavar="NAME", help="the pour's name, as KiCad shows it; an unnamed pour as NET:LAYER, GND:F.Cu")
    p.add_argument("--spokes", action="store_true", help="every pour on the board joins its pads by 10 mil spokes across a 10 mil gap; fills dropped")
    p.add_argument("--spoke-width", type=U.arg("--spoke-width"), default=None, metavar="MIL", help="--spokes: spoke width, mil (default 10); wider for a pour or pad that carries amps")
    p.add_argument("--nets", nargs="+", default=None, metavar="NET", help="--spokes: only these nets' pours (the rest untouched)")
    p.add_argument("--pads", nargs="+", default=None, metavar="REF.PIN", help="--spokes: these pads' own spoke width, every pour they meet (a 15 A pin on the ground pour)")
    p.add_argument("--add", nargs=2, default=None, metavar=("NET", "LAYER"), help="a new pour for NET on LAYER, pads on spokes, one fill priority above the pours already there; "
                   "names it an island when other NET pours on LAYER exist and none touches it")
    p.add_argument("--rect", default=None, metavar="X,Y,W,H", help="--add's rectangle: mm, board frame like look's window, (X, Y) its bottom-left corner; "
                   "left out, the outline's extent (a plane)")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=0.2, metavar="MIL", help="--add: clearance to other nets, mil (default 7.9, 0.2 mm)")
    p.add_argument("--keepout", nargs="+", default=None, metavar="REF", help="a circle no pour fills around each part, every copper layer, "
                   "tracks and vias allowed: touch electrodes")
    p.add_argument("--margin", type=float, default=1.5, help="--keepout: mm past the part's farthest pad edge (default 1.5)")
    p.add_argument("--radius", type=float, default=None, help="--keepout: the circle's radius from the part's origin, mm, in place of --margin")
    p.add_argument("--priority", nargs=2, default=None, metavar=("NAME", "N"), help="that pour's fill priority, NAME as --fit takes it (NET:LAYER sets every pour of NET there); "
                   "the highest takes the copper where pours overlap. Prints the layer's pours, highest first")
    p.add_argument("--min-width", type=U.arg("--min-width"), default=None, metavar="MIL", help="every pour whose minimum width is under MIL raised to MIL, fills dropped (7.9, 0.2 mm: no neck DRC's min_connection refuses)")
    p.add_argument("--remove", default=None, metavar="NET", help="every pour of NET off the board, keepouts and copper untouched: for ground vias laid against the pour and ground then traced")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("layers", help="a 2-layer KiCad board to 4 in place: In1.Cu and In2.Cu, a fab's stackup, copper untouched",
                       description=_layers.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("count", type=int, help="copper layers wanted: 4")
    p.add_argument("--stackup", default="jlc-4layer", metavar="TEMPLATE",
                   help="a rules template in ~/tools/pcb/rules carrying a stackup, or a path to one (default jlc-4layer: JLC04161H-7628)")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("where", help="every clear spot a part fits, ranked by ratline, none in a connector's legend band but a small part's where the names can print on the back; or the nearest clear spots for a via. Writes nothing")
    p.add_argument("file", type=Path)
    p.add_argument("what", nargs="+", help="REF [REF ...], or: via X Y (board frame, KiCad's Y negated). Each part's best spot is held for it until the board changes, so the next part, in this list or the next where, is offered another")
    p.add_argument("--near", default=None, metavar="REF.PIN", help="search around that pin; rank by distance from it first")
    p.add_argument("--at", nargs=2, type=float, default=None, metavar=("X", "Y"), help="search around a point, board frame")
    p.add_argument("--radius", type=float, default=None, help="mm around the origin (a part: 20, a via: 5)")
    p.add_argument("--step", type=float, default=0.5, help="mm between the spots tried (default 0.5)")
    p.add_argument("--top", type=int, default=8, help="rows to print (a via: 3)")
    p.add_argument("--bands", action="store_true", help="keep every connector's legend band clear even though the circuit file has no `devboard` line")
    p = sub.add_parser("cleanup", help="hand-drawn or imported copper tidied: collinear joints merged, staircases straightened, detours cut, every end put on its anchor and every track squared to 0/45/90, KiCad's DRC the judge of each round; a board pcb astar routed is refused: its copper needs none")
    p.add_argument("file", type=Path)
    p.add_argument("--batch", action="store_true",
                   help="the whole cleanup, its staircases gated together as its detours are (a stair KiCad names in a new fault refused, the rest "
                        "checked again) instead of one DRC each: a third of the time on a four-layer board, the board written still one KiCad's "
                        "DRC passed against the board it came in as; which stairs stand can differ from the default's")
    p.add_argument("--force", action="store_true",
                   help="run it even on a board routed by pcb astar")
    p = sub.add_parser("strip", help="every track, via and pour off a KiCad board, parts untouched; --net limits it")
    p.add_argument("file", type=Path)
    p.add_argument("--net", default=None, help="only these nets, a comma list")
    p.add_argument("--at", default=None, metavar="X,Y", help="only the track or via whose copper covers this point, board frame (KiCad's Y negated); each cut is named with its net and layer")
    p.add_argument("--end", action="store_true", help="with --at: only the copper that ends at the point (a track end, a via's centre): a stub laid over a bus, not the bus")
    p.add_argument("--no-fence", action="store_true", help="with --at: no fence where the cut track ran (by default one keeps the re-route from laying it back)")
    p.add_argument("--layer", default=None, choices=("F.Cu", "B.Cu", "In1.Cu", "In2.Cu"), help="with --at: only the copper on this layer (a via that spans it counts); default every layer")
    p.add_argument("--keep", default=None, metavar="BLOCK[,BLOCK]", help="these blocks' routing stays: a track or via of a block's own nets, wholly inside its parts' area")
    p.add_argument("--pours", action="store_true", help="only the pours (of --net), every track and via kept")
    p.add_argument("--stitch", action="store_true", help="only the vias (of --net) no track ends in: a pcb via --stitch lattice off, the rest kept")
    p.add_argument("-o", type=Path)
    # harvest and stamp went out with holes' lines in 5fbd1131 by accident: the verbs, their help and
    # tuck's pointer stayed; back after the blind node build met "invalid choice: 'stamp'"
    for verb, what in (("harvest", "a routed design's copy of a library block, cut and renamed, as the block's own board"),
                       ("stamp", "a library block's board onto this board's copy of the block: its arrangement and its copper")):
        p = sub.add_parser(verb, help=what, description=_attr("pcb.blockboard", "__doc__"),
                           formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("file", type=Path, help="the donor board" if verb == "harvest" else "the board with the pasted copy")
        p.add_argument("block_dir", type=Path, nargs=None if verb == "harvest" else "?",
                       help="the library block, by name (stepper-driver, found in ~/tools/library/blocks) or folder")
        p.add_argument("--block", required=(verb == "harvest"), help="the block line in this design's circuit file that names the copy")
        if verb == "harvest":
            p.add_argument("--force", action="store_true", help="replace the block's board; the old one is kept")
        else:
            p.add_argument("--map", default=None, metavar="REF=DONOR,...",
                           help="pair parts by name, this board's ref = the donor's; block_dir is then any routed .kicad_pcb")
            p.add_argument("--from", dest="donor", default=None, metavar="BLOCK",
                           help="a placed block on this board whose copper is copied; no block_dir")
            p.add_argument("--to", nargs="+", default=None, metavar="BLOCK", help="its siblings, which get the copy")
            p.add_argument("--net", default=None, metavar="NET,...",
                           help="with --from: these of the donor's nets, laid even where the sibling has copper (default: its own nets the sibling has none on)")
    p = sub.add_parser("keep", help="save the board's state under a name in build/pcb; no name lists what is kept")
    p.add_argument("file", type=Path)
    p.add_argument("name", nargs="?", default=None, help="the checkpoint: build/pcb/NAME.<name><suffix>")
    p.add_argument("--force", action="store_true", help="overwrite a checkpoint of that name, no dated copy of the old one (without it the old one is kept as NAME-YYYYMMDD-HHMM, said)")
    p = sub.add_parser("back", help="the board back to a kept state; the board it replaces is kept as before-back")
    p.add_argument("file", type=Path)
    p.add_argument("name", help="a name from `pcb keep FILE`")
    p = sub.add_parser("fanout", help="a straight stub and a via off the pins of one part that must change layer, out past the tip or in under the body, staggered; one jog where straight will not fit; on two layers every via keeps a lane out (KiCad)",
                       description=_attr("pcb.power", "fanout.__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("ref", help="the part: every surface pad on a net with another pad, ground and plane nets too (two layers: power and plane nets only, ground to pcb via); "
                               "never a differential pair, nor a tracked pad, nor one with a same-net via within 1 mm")
    p.add_argument("--net", default=None, help="only these nets, a comma list; a pair net named here is fanned")
    p.add_argument("--signals", action="store_true", help="two layers: the signal pins too, each via kept only with a lane out on the other layer")
    p.add_argument("--via", type=U.arg("--via"), default=None, metavar="MIL", help="via diameter, mil (default: the Default net class's, 32)")
    p.add_argument("--drill", type=U.arg("--drill"), default=None, metavar="MIL", help="via hole, mil (default: the Default net class's, 16)")
    p.add_argument("--reach", type=float, default=2.5, help="how far past the pad's end a via may go, mm (default 2.5)")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=None, metavar="MIL", help="override the board clearance, mil (default: kicad.rules; a classed net keeps its class clearance)")
    p.add_argument("--nc", action="store_true", help="fan out NC pads too (no net, or unconnected-(...)); skipped by default")
    p.add_argument("-o", type=Path)
    p = sub.add_parser("wire", help="a trace between two pads, or a pad and its net's copper")
    p.add_argument("file", type=Path)
    p.add_argument("pairs", nargs="?", default=None,
                   help='"U1.22 C1.1; R10.1 BRAKE_SIGNAL": a net name for the second lays to the nearest point on that net\'s tracks or vias')
    p.add_argument("-o", type=Path, default=None, help="output; default in place")
    p.add_argument("--near", action="store_true",
                   help="the pairs from the circuit file's `near` lines, in file order, each line's pads joined nearest-first, "
                        "each run at its net's class width (the .kicad_pro, from the circuit file's class lines); a line led by "
                        "a ground pad and a pair already joined by copper are skipped; on a net with a pour only a bypass pair "
                        "(a cap's pad and the pin its `bypass` line names) is laid; a pair that needs a detour past 1.5x "
                        "its straight gap is named and left; a pair with a pad on each side is laid through the board, "
                        "a via beside one of the two pads and a run on each side. Each `tap PIN PAD` line goes first, PIN's "
                        "only run, fenced for the router; nothing else lands on PIN or the run")
    p.add_argument("--easy", action="store_true",
                   help="with --near: then every other net's gaps, shortest first, wherever a straight, an L or one 45 fits, "
                        "round the vias already down (after pcb via BOARD GND), "
                        "each pad to the nearest pad, via or track (a T on its centre line) of its net's other copper; "
                        "at each net's class width, ground left to the pour")
    p.add_argument("--skip", default=None, metavar="REF|BLOCK,...",
                   help="with --near/--easy: these parts, or every part of these blocks (build/pcb/blocks.json), "
                        "left alone for hand work, nothing else; a fine-pitch part is fanned out first instead (pcb fanout)")
    p.add_argument("--only", default=None, metavar="REF|BLOCK,...",
                   help="with --near/--easy: only these parts' pads, or every part of these blocks; every other part as --skip "
                        "(after a hand move: the moved parts' gaps and nothing else)")
    p.add_argument("--layer", default=None, help="F.Cu or B.Cu on a KiCad board; default the pads' side, top for through pads")
    p.add_argument("--width", type=U.arg("--width"), default=None, metavar="MIL", help="track width, mil, on a KiCad board; default the board's rule; not with --near")
    p.add_argument("--clearance", type=U.arg("--clearance"), default=None, metavar="MIL", help="clearance, mil, on a KiCad board; default the board's rule")
    p.add_argument("--hv", nargs="?", const="top", choices=("top", "bottom"), default=None,
                   help="two layers: horizontal runs on this one (default top), vertical on the other, a via at each turn")
    p.add_argument("--via", type=U.arg("--via"), default=0.6, metavar="MIL", help="with --hv or --through: via diameter, mil (default 24)")
    p.add_argument("--drill", type=U.arg("--drill"), default=0.3, metavar="MIL", help="with --hv or --through: via drill, mil (default 12)")
    p.add_argument("--path", default=None, metavar="PATHS",
                   help='copper laid exactly as told, no search: "U1.9 100,-52 96,-52 via bottom 96,-20 60,-20 via top U3.11; U4.11 30,-20 via": '
                        'each path starts on a pad (its net, its layer), or NET@X,Y on that net at a point, on top; X,Y a straight run to that point (board frame); via a via there, then top|bottom '
                        'the layer on; a pad ends a run on it. For a pattern that is known (a bus, a fan); DRC after says what it got wrong')
    p.add_argument("--through", nargs="+", default=None, metavar="X,Y",
                   help="one pair only: a via at each point (board frame), the legs alternating layers from the first pad's; pcb near finds the points")
    p.add_argument("--gate", action="store_true",
                   help="with --near: exit 1 with a placement: line for each near or tap run no straight, L or 45 laid (a gate before the route)")
    p.add_argument("--lock", action="store_true",
                   help="no pairs: every track and via already on the board locked, KiCad's lock, an explicit ask: pcb cleanup leaves them")
    p = sub.add_parser("keepout", help="a keepout (rule area) grown by MM on every side; --to-edge runs the side facing the board edge out to it: an antenna's clear area. "
                       "Each call overwrites the one before-keepout copy, so undo goes back one call: pcb keep BOARD NAME before a second")
    p.add_argument("file", type=Path)
    p.add_argument("--grow", type=float, default=0.0, help="mm added on every side (default 0)")
    p.add_argument("--to-edge", action="store_true", help="the side facing the nearest edge of the outline runs out to that edge")
    p.add_argument("--sides", default="left,right,top,bottom", help="which sides --grow moves, a comma list; leave out the side against the module, whose pads a keepout forbids (default all four)")
    p.add_argument("--name", default=None, help="which keepout, by its name in KiCad, when the board has more than one")
    p.add_argument("--add", default=None, metavar="LAYER[,LAYER]", help="a new keepout on these layers instead, at --rect; a fence that keeps other nets' tracks off a pour's layer while the pour fills")
    p.add_argument("--taps", action="store_true", help="a routed board: a no-pour keepout round every `tap` pin and its run whose net has a pour, a gap wider than the track, so the net's own pour cannot touch the tap")
    p.add_argument("--strip", nargs="?", const="", default=None, metavar="NAME", help="every fence (a keepout forbidding tracks or vias and nothing else) taken off, or every keepout named NAME: the route's scaffold, after the last route; pour, pad and footprint keepouts stay")
    p.add_argument("--rect", default=None, metavar="X,Y,W,H", help="with --add: mm, board frame, (X, Y) the bottom-left corner")
    p.add_argument("--lane", default=None, nargs=2, metavar="X,Y", help="with --add, instead of --rect: a straight lane between two board-frame points, --width wide; a ground highway the pour fills and no track or via enters")
    p.add_argument("--width", type=U.arg("--width"), default=1.524, metavar="MIL", help="with --lane: mil wide (default 60)")
    p.add_argument("--forbid", default="tracks,vias", help="with --add: what the keepout forbids, a comma list of tracks, vias, pads, copperpour, footprints (default tracks,vias)")
    p.add_argument("-o", type=Path, default=None, help="output; default: the board itself")
    p = sub.add_parser("tuck", help="satellites against their pins, wired, none in a connector's legend band")
    p.add_argument("file", type=Path)
    p.add_argument("chip", nargs="*", help="the anchor: any part; the rest of its block tucks in against it. Several tuck in turn in one call; REF:MIL gives one its own gap (U11:180). None named: the circuit file's `tuck REF [MIL]` lines, in order")
    p.add_argument("--reach", type=float, default=10.0, help="mm outward to search")
    p.add_argument("--gap", type=lambda v: U.arg("--gap")(v) / U.MIL, default=None, metavar="MIL",
                   help="mil from the chip's pad edge to the satellite's pad edge; REF:MIL overrides it per anchor. "
                        "The gap is egress room: a satellite column standing against the pins blocks the other pins on that "
                        "side from getting out (two caps can block egress from the top two pins, and those "
                        "components need to scoot out to give room for them to connect while leaving space for the other pins, too'). "
                        "Default, per pin: the standoff off its row, the one rule put and report hold a board to: "
                        "100 mil off a row pitched under 1 mm with more than four pins, 60 mil off any other row, 19.7 mil (0.5 mm) "
                        "off a pin in no row; no satellite lands inside any row's standoff. A part named on a near line with any "
                        "part with a row of pins, a connector too (a USB-C's CC resistors), stands the same off that row and lands "
                        "on its pin's side ('J1 should be treated the same way ICs are'); a bigger gap costs bypass "
                        "loop area. pcb report's rule 1 says when a side is crowded")
    p.add_argument("--lie", choices=("along", "out"), default="out", help="the part lies along the pad row (the wire hits it from the side) or points outward")
    p.add_argument("--blocks", type=Path, default=None, help="a blocks.json (seed writes build/pcb/blocks.json); without one, every part is a candidate")
    p.add_argument("--hold", default="", help="parts tuck must not move this run, besides every connector; a comma list. Nothing is locked in the file")
    p.add_argument("--bands", action="store_true", help="keep every connector's legend band clear even though the circuit file has no `devboard` line (no pin names will print)")
    p.add_argument("-o", type=Path, default=None, help="output; default: the board itself")
    p = sub.add_parser("diff", help="what changed between two saves of a board: parts, tracks per net, vias, blocks. Writes nothing")
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p = sub.add_parser("live", help="the open KiCad 11 PCB editor made to match the file, every kind (poses, copper, zones, outline, graphics, text, groups), by diff, one undo step; stops before overwriting an edit made in the window",
                       description=_live("__doc__"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, help="the KiCad board; the editor must have a board of this name open")
    p.add_argument("--save", action="store_true", help="have KiCad write the board after the push, in the 11 format (10.0.6 does not open it); default: the window holds it unsaved")
    p.add_argument("--take-window", action="store_true", help="where the window holds edits the file does not, write those into the file first, then push the rest")
    p.add_argument("--force", action="store_true", help="push over edits made in the window (they are listed, then overwritten)")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("move", help="one part moved in the open KiCad 11 PCB editor with its copper: dragged with shove by KiCad's router in a window, else stubs bent after it and what breaks routed again by astar; DRC-gated, one commit; unsaved there (--save writes)",
                       description="One part moved in the open KiCad 11 editor with its copper. On the board file, no editor: pcb move BOARD --part REF[,REF] "
                                   "(--to X,Y[,DEG] | --by DX,DY [--turn DEG] [--about X,Y]) [--reach MM] [--again NET|REF.PIN,...] is pcb shift with those "
                                   "flags, its output and its undo (pcb back BOARD before-shift); pcb shift --help has it in full.")
    p.add_argument("file", type=Path, help="the KiCad board; the editor, when one is on the socket, must have a board of this name open")
    p.add_argument("ref", help="the part to move")
    p.add_argument("x", type=float, help="mm, board frame (Y up), like put")
    p.add_argument("y", type=float, help="mm, board frame (Y up); KiCad's Y negated")
    p.add_argument("--rot", type=float, default=None, help="degrees counter-clockwise; default: the turn it has")
    p.add_argument("--save", action="store_true", help="have KiCad write the board after the move, in the 11 format; default: the window holds it unsaved")
    p.add_argument("--relay", action="store_true", help="the relay on the board file, no editor needed (also taken when no PCB editor is on the socket): --save writes the result over BOARD, else BOARD is untouched and the relaid copy's path is printed")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("highlight", help="the named nets lit in the open KiCad 11 editor, the rest dimmed; no nets clears it. Writes nothing")
    p.add_argument("file", type=Path, help="the KiCad board the editor has open")
    p.add_argument("nets", nargs="*", help="net names as the board has them")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("select", help="the named pads (REF.PAD), footprints (REF) and vias (via:NET) selected in the open KiCad 11 editor, alone; none clears. Writes nothing")
    p.add_argument("file", type=Path, help="the KiCad board the editor has open")
    p.add_argument("items", nargs="*", help="REF.PAD, REF or via:NET")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("selected", help="what the open KiCad 11 editor has selected: references, the nets of selected pads and tracks. Writes nothing")
    p.add_argument("file", type=Path, help="the KiCad board the editor has open")
    p.add_argument("--socket", default=_live("WINDOW"), help=_live("SOCKET_HELP"))
    p = sub.add_parser("report", help="the placement against the style rules (pcb/docs/style.md). Writes nothing",
                       epilog=_attr("pcb.report", "HELP"), formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--json", action="store_true", help="the same report as one plain JSON object")
    # VERB --help says what `tools pcb` says for it, the same lines. put's
    # --help printed pcb.edit's docstring alone,
    # while `every placed part and track untouched` sat one level up under
    # a different name and was found by accident
    for name, sp in sub.choices.items():
        m = _manual(name)
        if m:
            sp.description = m + ("\n\n" + sp.description if sp.description else "")
            sp.formatter_class = argparse.RawDescriptionHelpFormatter
    sub.metavar = "VERB"
    # a net named for a negative rail (-5VA, -12V) is a value, not a flag: no pcb flag starts with a digit
    # (`pcb pour BOARD --add -5VA In3.Cu`, `pcb via BOARD GND -5VA`; argparse took only -5 and -5.0 as values)
    for sp in sub.choices.values():
        sp._negative_number_matcher = re.compile(r"^-\d")
    sub._choices_actions = []     # `pcb --help` is the docstring's table, one line per verb; argparse's own list under it said each verb twice
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["where"]:
        # zsh does not split an unquoted "$a": `for a in "C1 --near U1.3"; do pcb where B $a` passed one
        # word, where named no component, and a grep after it printed nothing (svf run 5, row 20)
        import shlex
        argv = argv[:2] + [w for t in argv[2:] for w in (shlex.split(t) if any(ch.isspace() for ch in t) else [t])]
    if argv[:1] == ["move"]:
        # a routed board's file and not the window: pcb shift's flags, which the window's move has none of
        from . import shift as _shift
        if any(w.split("=", 1)[0] in _shift.MOVES for w in argv):
            argv = ["shift", *argv[1:]]
    tail, dashed = [], False
    if argv[:1] in (["reroute"], ["shift"], ["scoot"], ["free"], ["guide"]) and "--" in argv:
        # astar's own flags after `--`, passed as they are
        argv, tail, dashed = argv[:argv.index("--")], argv[argv.index("--") + 1:], True
    if argv[:1] == ["shift"]:
        # a place left of the origin, a turn clockwise, a negative rail's net: a value that begins with `-` is its flag's
        from . import shift as _shift
        argv = argv[:1] + _shift.joined(argv[1:])
    elif argv[:1] in (["scoot"], ["free"], ["guide"]):
        from . import scoot as _scoot
        argv = argv[:1] + _scoot.joined(argv[0], argv[1:])
    a = ap.parse_args(argv)
    if a.cmd in ("reroute", "shift", "scoot", "free", "guide"):
        a.args = tail
        a.dashed = dashed                    # (pcb shift: a bare `--` is no route flag at all, not the last route's)
    global _ARGV
    _ARGV = argv
    start = time.time()
    rc = _run(a)
    _talk_back(a, start, rc)
    return rc


DRC_RAN = ("ground", "bus", "fanout", "thermal", "outline", "wire", "rules", "astar")   # their last act was KiCad's DRC


def _free_line(board: Path, found: dict) -> str:
    """The `pcb free` command for the pads KiCad finds open, the caller's to run: it lifts the copper
    within 2 mm (then 3) of each pad, whichever net's. The route's flags go with it (its findings file)."""
    import shlex
    pads = found.get("open_pads") or []
    if not pads:
        return ""
    return (f". Or the shut-in pads freed: pcb free {shlex.quote(str(board))} --pin {','.join(pads)}"
            " lifts the copper within 2 mm (then 3) of each pad, whichever net's, and routes that patch again with this route's flags")


def _astar_next(board: Path, found: dict) -> str:
    """pcb astar's next: line, from what its last lines named (astar.run's a.found): the open nets with
    the nets astar names in their way, the near runs it took long, as the pcb reroute line that lays
    them again. A route with nothing to name: keep, and the verb for the next change."""
    from . import reroute
    opens, way = found.get("open", []), found.get("way", [])
    long = [e for e in found.get("near", []) if e.get("long")]
    bare = found.get("thermal", [])
    again = f"pcb reroute {board} NET ... | --part REF | --block NAME"
    if opens:
        return (f"{len(opens)} net(s) open. {reroute.command(board, opens + way)} lifts "
                + (f"them with the nets astar names in their way ({' '.join(way)}) and routes them together" if way else "and routes them again")
                + f", every other net kept; a part in the way moved first: pcb put, then pcb reroute {board} --part REF, "
                  f"or pcb shift {board} --part REF --by DX,DY (the part moved with its copper, the open nets laid with it)"
                + _free_line(board, found))
    if long or bare:
        nets = list(dict.fromkeys([e["net"] for e in long] + [e["net"] for e in bare if e.get("net")]))
        e = long[0] if long else None
        return (f"the board is routed, with the findings above ({_work(board) / (board.stem + '.astar-findings.json')}). "
                + (f"A near run astar took long is its part moved, then its nets alone laid again: pcb where {board} {e['pad'].split('.')[0]} --near {e['mate']} "
                   f"names the spots, pcb put {board} \"put {e['pad'].split('.')[0]} X Y\", then pcb reroute {board} --part {e['pad'].split('.')[0]}; "
                   f"or pcb shift {board} --part {e['pad'].split('.')[0]} --to X,Y, the part moved with its copper. " if e else "")
                + (f"These nets as the parts stand: {reroute.command(board, nets)}. " if nets else "")
                + f"Every other net stays as routed; pcb keep {board} NAME keeps this route")
    return (f"pcb keep {board} NAME keeps this route; a part moved with its copper: pcb shift {board} --part REF --by DX,DY; "
            f"a net, a moved part or a block laid again, the rest kept: {again}")


def _put_next(a, board: Path, after: bool = False) -> str:
    """The look's part of a put's next: line. A put that drew nothing: the `pcb look` line of each
    window it named, which draws it. `put --look`: the crops it drew. A `put --lines` replay names no window."""
    wins = getattr(a, "windows", None)
    if getattr(a, "look", False) and not a.lines:
        said = "the look-put crops above, each one opened"
    elif wins:
        said = " and ".join(wins) + (" draws what moved" if len(wins) == 1 else " draw what moved")
    elif a.lines and not getattr(a, "look", False):
        said = f"pcb look {board} draws the board as the lines left it"
    else:
        return ""
    return f"; {said}" if after else f"{said}; then "


def _talk_back(a, start: float, rc: int) -> None:
    """The last lines of a verb that wrote a board: the check it has not
    had yet, then the undo. Every writing verb keeps
    build/pcb/NAME.before-<verb> first (_keep), so a before-copy newer
    than this run is the proof it wrote, and its name is the undo. Until
    Without it a put ends on a path and no verb names what comes next."""
    if a.cmd == "seed":
        board = Path(a.sheet).with_suffix(".kicad_pcb")
        if rc == 0 and board.exists() and board.stat().st_mtime >= start:
            # process.md 6 in its order, as `sch status` says it: the seed's next: said
            # `pcb tuck` and the thermo run skipped the outline and the pins
            design = board.parent.parent if board.parent.name == "kicad" else board.parent
            print(f"next: pcb outline --rect W H --into {board} (the brief's size, or the old board's after --over); the connectors, then the MCU and chips, "
                  f"by pcb put, each block's root; sch pins {design} --search (an MCU board; a board with no MCU skips it); "
                  f"pcb propose {board} --block NAME per block about its root (a block with a record: pcb stamp); the mounting (ears or holes); pcb report; then the look, pcb review "
                  f"(a bigger board by sections, ~/tools/pcb/docs/sections.md)")
        return
    board = getattr(a, "into", None) or getattr(a, "file", None)
    if board is None and getattr(a, "sheet", None):         # update: the board beside the sheet
        board = Path(a.sheet).with_suffix(".kicad_pcb")
    if a.cmd in ("keep", "blocks", "drc", "report", "egress", "odd", "gaps", "nets", "diff", "info", "look", "stamp", "selected", "select", "highlight", "propose", "reroute", "shift", "scoot", "free", "guide") or not isinstance(board, Path) \
            or (a.cmd == "silk" and rc) or (a.cmd == "pull" and a.live) or (a.cmd in ("live", "move") and not a.save):                    # stamp names its own; a refused silk prints its own next: and undo:
        return
    if board.suffix.lower() != ".kicad_pcb":
        return
    before = _states(board) / f"{board.stem}.before-{a.cmd}{board.suffix}"
    if not before.exists() or before.stat().st_mtime < start:
        return
    if a.cmd == "via":
        print(f"next: pcb astar {board}, the route: it routes into the pours and wires nothing they join (~/tools/pcb/docs/routing.md)")
    elif a.cmd == "pour" and a.add:
        print(f"next: the other pours (ground's and each rail's), then pcb astar {board}: the near runs, a via to its pour beside every pad, the route")
    elif a.cmd == "fanout" and board.suffix.lower() == ".kicad_pcb":
        print(f"next: pcb wire {board} --near, its runs landing on these stubs and vias; then pcb via {board} GND and the easy runs "
              f"(~/tools/pcb/docs/routing.md)")

    elif a.cmd == "move":
        print(f"next: pcb look {board} {a.ref}; {board.name} is in the 11 format now (10.0.6 does not open it)")
    elif a.cmd == "live":
        print(f"next: pcb pull --live {board} should report no difference; {board.name} is in the 11 format now (10.0.6 does not open it)")
    elif a.cmd == "layers":
        print(f"next: pcb rules {board} --template {a.stackup}, the floors this stackup is made to; "
              f"then pcb pour {board} --add GND In1.Cu for the ground plane")
    elif a.cmd == "tuck" and board.suffix.lower() == ".kicad_pcb":
        print(f"next: pcb look {board} ANCHOR: do the pins the satellites do not serve still get out between the chip and the "
              f"column? If not, tuck again with a bigger --gap (or REF:MIL); when the placement is done, the layout agent before "
              f"any copper: {_layout_look(board)}")
    elif a.cmd == "put" and board.suffix.lower() == ".kicad_pcb" and not getattr(a, "reopened", None):
        print(f"next: {_put_next(a, board)}the names of the parts just put, beside them: pcb silk {board} REF ... "
              f"(a block is placed when its silk is good; a label with no spot moves a part now, not after the route); "
              f"every accepted line is in {_work(board) / (board.stem + '.puts')}, a block's record once "
              f"curated into its circuit file (`put ROOT` first; sch help-format); when the placement is done, the layout agent before any copper: "
              f"{_layout_look(board)}")
    elif a.cmd == "astar":
        print("next: " + _astar_next(board, getattr(a, "found", {})))
    elif a.cmd == "strip" and a.net and not a.at and not a.pours:
        import shlex
        nets = [n for n in a.net.replace(",", " ").split() if n]
        print(f"next: pcb astar {board} --nets {shlex.quote(','.join(nets))} routes them back, every other net kept (pcb reroute {board} NET ... is the two in one, "
              f"with the nets before and after)")
    elif a.cmd == "put" and getattr(a, "reopened", None):
        refs, nets = a.reopened
        from . import reroute
        print(f"next: {reroute.command(board, parts=refs)}: the move opened copper that was joined ({' '.join(nets)}); the nets on "
              f"{' '.join(refs)} lifted and routed again, every other net kept; or the part moved with its copper in place of this put: "
              f"pcb back {board} before-put, then pcb shift {board} --part REF --to X,Y[,DEG] (the put's own place)" + _put_next(a, board, after=True))
    elif board.suffix.lower() == ".kicad_pcb":
        print(f"next: pcb keep {board} NAME, once this board is worth more than one undo" if a.cmd in DRC_RAN
              else f"next: pcb drc {board}")
    print(f"undo: pcb back {board} before-{a.cmd}")


def _run(a) -> int:
    """The verb itself; main parses, runs it, and says what comes after."""
    if a.cmd == "outline":
        return _outline(a)
    if a.cmd in ("ground", "bus", "fanout", "thermal"):
        return _copper(a, a.cmd)
    if a.cmd == "via":
        return _via(a)

    if a.cmd == "widths":
        if a.set is not None or a.at:
            return _set_widths(a)
        from . import power
        for line in power.widths(a.file, a.nets):
            print(line)
        return 0
    if a.cmd == "current":
        argv = list(_ARGV)
        if getattr(a, "all", False) and a.file and not getattr(a, "loops", None):
            # the loops come from the circuit file (sch.circuit, this env); the solve may hand off to pcb's venv
            import json as _json
            from . import loops
            spec = loops.find(Path(a.file))
            a.loops = str(Path(a.o).with_suffix(".find.json") if a.o else Path(a.file).with_name(f"loops-{Path(a.file).stem}.find.json"))
            Path(a.loops).write_text(_json.dumps(spec, indent=1))
            print(f"  loops from the circuit file: {a.loops}")
            argv = argv + ["--loops", a.loops]
        if getattr(a, "refill", False) and a.file:
            # the refill runs here (it needs lcsc2kicad, which pcb's own venv lacks); the solve gets the filled copy
            from .fill import refill
            filled = (Path(a.o).parent if a.o else Path(a.file).parent) / f"{Path(a.file).stem}-refilled.kicad_pcb"
            why = refill(Path(a.file), filled)
            if why:
                raise SystemExit(f"pcb current --refill: {why}")
            print(f"  refilled by KiCad: {filled}")
            argv = [str(filled) if x == str(a.file) or Path(x) == Path(a.file) else x for x in argv if x != "--refill"]
            a.file, a.refill = filled, False
        rc = _numeric_venv("current", argv)
        if rc is not None:
            return rc
        from . import current
        return current.run(a)
    if a.cmd == "coupling":
        rc = _numeric_venv("coupling", list(_ARGV))
        if rc is not None:
            return rc
        from . import coupling
        return coupling.run(a)
    if a.cmd == "heat":
        from . import heat
        return heat.run(a, _work(a.file), _rsvg)
    if a.cmd == "rules":
        return _rules(a)
    if a.cmd == "nets":
        return cmd_nets(a)
    if a.cmd == "drc":
        return _drc(a)
    if a.cmd == "refill":
        return _refill(a)
    if a.cmd == "egress":
        from . import egress
        return egress.run(a)
    if a.cmd == "odd":
        from . import odd
        return odd.run(a)
    if a.cmd == "gaps":
        from . import gaps
        return gaps.run(a)
    if a.cmd == "propose":
        from . import propose
        return propose.run(a.file, a.root, a.hold, a.drafts, a.cap, look=not a.no_look, block=a.block, blocks=a.blocks, gap=None if a.gap is None else a.gap / U.MIL,
                           take=not a.no_take)
    if a.cmd == "report":
        from . import report
        rep = report.report(a.file)
        if a.json:
            import json
            print(json.dumps(rep, indent=1))
        else:
            print("\n".join(report.lines(rep)))
        return 0
    if a.cmd == "diff":
        return _diff(a)
    if a.cmd == "blocks":
        return _blocks_cmd(a)

    if a.cmd == "update":
        return _update(a)
    if a.cmd == "pour":
        return _pour(a)
    if a.cmd == "layers":
        return _layers(a)
    if a.cmd == "silk":
        return _silk(a)
    if a.cmd == "fab":
        return _fab(a)
    if a.cmd == "where":
        a.radius_given = a.radius is not None
        if a.radius is None:
            a.radius = 20.0
        if a.what and a.what[0].lower() == "via" and a.top == 8:
            a.top = 3
        return _where(a)
    if a.cmd == "strip":
        return _strip(a)
    if a.cmd == "cleanup":
        if a.file.suffix.lower() != ".kicad_pcb":
            raise SystemExit("cleanup is for a KiCad board")
        astar_findings = _work(a.file) / f"{a.file.stem}.astar-findings.json"
        if not getattr(a, "force", False) and astar_findings.is_file():
            raise SystemExit(
                f"cleanup: {a.file.name} was routed by pcb astar ({astar_findings}); "
                "its copper needs no cleanup (pcb/docs/routing.md). "
                "Use pcb reroute or pcb strip --at on what looks wrong, or pass --force to run cleanup anyway"
            )
        from . import cleanup
        return cleanup.run(a.file, _keep, batch=a.batch)
    if a.cmd == "harvest":
        return _harvest(a)
    if a.cmd == "stamp":
        return _stamp(a)
    if a.cmd == "keep":
        return _keep_cmd(a)
    if a.cmd == "back":
        return _back(a)
    if a.cmd == "put":
        return _put(a)

    if a.cmd == "seed":
        return _seed(a)
    if a.cmd == "pull":
        if not a.live:
            raise SystemExit(f"pcb pull --live {a.file}: pull reads the open KiCad 11 editor against the file")
        from . import live
        return live.pull_live(a.file, a.socket, write=a.write, work=_work(a.file))
    if a.cmd == "live":
        from . import live
        if a.save:
            _keep(a.file, "live")
        if a.force and a.take_window:
            raise SystemExit("pcb live: --force overwrites the window's edits, --take-window keeps them; one of the two")
        return live.run(a.file, a.socket, a.save, _work(a.file), force=a.force, take_window=a.take_window)
    if a.cmd == "move":
        from . import move
        if a.save:
            _keep(a.file, "move")
        return move.run(a.file, a.ref, a.x, a.y, a.rot, a.socket, a.save, _work(a.file) / "move", relay_only=a.relay)
    if a.cmd == "highlight":
        from . import live
        return live.highlight(a.file, a.nets, a.socket)
    if a.cmd == "select":
        from . import live
        return live.select(a.file, a.items, a.socket)
    if a.cmd == "selected":
        from . import live
        return live.selected(a.file, a.socket)
    if a.cmd == "wire":
        return _wire(a)
    if a.cmd == "near":
        return _near(a)
    if a.cmd == "astar":
        from . import astar
        return astar.run(a, keep=_keep, work=_work, drc=_drc)
    if a.cmd == "reroute":
        from . import reroute
        return reroute.run(a, keep=_keep, work=_work)
    if a.cmd == "shift":
        from . import shift
        return shift.run(a, keep=_keep, work=_work)
    if a.cmd in ("scoot", "free", "guide"):
        from . import scoot, shift
        return shift.run(a, keep=_keep, work=_work, verb=scoot.VERBS[a.cmd])

    if a.cmd == "review":
        return _review(a)
    if a.cmd == "accept":
        from . import review as RV
        import datetime
        if a.file.suffix.lower() != ".kicad_pcb":
            raise SystemExit("accept is for a KiCad board")
        ok, msg = RV.accept(a.file, _load(a.file), "copper" if a.copper else "board", a.words, a.date or datetime.date.today().isoformat(),
                            look=getattr(a, "look", None) or "")
        print(("" if ok else "refused: ") + msg)
        return 0 if ok else 1
    if a.cmd == "render":
        return _render(a)
    if a.cmd == "envelope":
        return _envelope(a)
    if a.cmd == "repoint":
        from . import library
        return library.repoint(a.design, dry_run=a.dry_run, report=a.report, variants=a.variants)
    if a.cmd == "package":
        from . import library
        return library.package(a.design, dry_run=a.dry_run)
    if a.cmd == "models":
        from . import models
        if a.file.suffix.lower() != ".kicad_pcb":
            raise SystemExit("models is for a KiCad board")
        return models.run(a.file, a.map, a.write, a.socket, _work(a.file))
    if a.cmd == "tuck":
        return _tuck(a)


    if a.cmd == "keepout":
        return _keepout(a)
    b = _load(a.file)
    if a.cmd == "info":
        _info(b)
        return 0

    if a.preview:
        if not a.what or "," in a.what:
            raise SystemExit("--preview wants a part: pcb look BOARD J3 --preview")
        return _preview(a, b)
    layer = _layer_arg(b, a.layer) if a.layer else None
    sh, hi, on = look_view(a.show, a.hide, layer)
    clip, name = _window(b, a.what, a.margin)
    # about 1600 px on the long side whatever the window: a close-up at a flat 10 px/mm came out 180 px wide
    px = a.px or round(max(2.0, min(80.0 if a.what else 20.0, 1600.0 / max(1e-6, clip[2] - clip[0], clip[3] - clip[1]))), 1)
    notes = list(b.guesses)
    # the title says the window as the argument takes it (x,y,w,h), so it copies back; the file name keeps
    # the underscores: two looks failed on an agent pasting the title's 2_3_10_8 into the argument
    shown = a.what.strip() if a.what and "," in a.what else name
    title = f"{b.path.name}  {shown}  {px:g} px/mm"
    if a.layer:
        title += f"  {dict(in1='In1.Cu', in2='In2.Cu').get(a.layer, a.layer)} alone; exact gaps and via fits: pcb near"
    blocks = _blocks(a.file, quiet=True).get("blocks") if a.blocks else None
    lit = look_lit(b, a.lit) if a.lit else None
    colour = None if lit else "nets" if a.nets else "ground" if a.ground else None
    lit_line = None
    if lit:
        from .render import lit_colours
        x0, y0, x1, y1 = clip
        cols = lit_colours([n for n, _ in lit])
        here_ = {p.net for c in b.components for p in c.pads if x0 <= p.x <= x1 and y0 <= p.y <= y1} \
            | {t.net for t in b.traces if any(x0 <= q[0] <= x1 and y0 <= q[1] <= y1 for q in t.points)}
        lit_line = "  lit: " + ", ".join(f"{b.nets[n]} {cols[n][1]}" + (f" ({w})" if w != b.nets[n] else "")
                                         + ("" if n in here_ else " (no pad or track end of it in this window)") for n, w in lit) \
            + "; the rest grey" + ("" if layer is not None or "top" not in on or "bottom" not in on else ", a lit net's bottom copper pale")
        title += "; lit: " + ", ".join(b.nets[n] for n, _ in lit)
    if colour == "nets":
        title += "; pads, tracks, ratlines in their net's colour, ground grey"
    egress = None
    if a.egress:
        from . import egress as E
        x0, y0, x1, y1 = clip
        inside = lambda c: any(x0 <= p.x <= x1 and y0 <= p.y <= y1 for p in c.pads)
        egress = E.for_board(a.file, b).board({c.ref for c in b.components if inside(c)} or None)
        k = E.counts(egress)
        title += f"; egress: {k['blocked']} of {k['pins']} pins blocked"
    svg = to_svg(b, clip, px, title, notes, layer=layer, blocks=blocks, colour=colour, egress=egress, show=sh, hide=hi,
                 lit=[n for n, _ in lit] if lit else None)
    # a view of its own goes to its own file: the first picture stays, the two open side by side
    tag = (f"-{a.layer}" if a.layer else "") + ("-blocks" if a.blocks and not a.layer else "") + (f"-{colour}" if colour else "") \
        + "".join(f"-{n}" for n in sh) + "".join(f"-no{n}" for n in hi) + ("-egress" if a.egress else "") \
        + ("-lit-" + "-".join(re.sub(r"[^A-Za-z0-9+.]+", "_", w).strip("_") for _n, w in lit) if lit else "")
    out = a.o or (_work(a.file) / "tiles" / f"look-{name}{tag}.svg")
    _write_look(out, svg)
    print(f"  {title}")
    for g in b.guesses:
        print(f"guess: {g}")
    if lit_line:
        print(lit_line)
    for line in look_lines(b, a.file, a.what.strip() if a.what else None, clip, on, px=a.px, lit=a.lit):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
