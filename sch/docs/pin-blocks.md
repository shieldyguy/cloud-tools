# Pin blocks: how a sheet is drawn

How every sheet is drawn and judged: `sch build` places by these rules,
`sch rules DESIGN` checks a drawing against them, and the drafter looks
with Every block and the tile's Templates in hand. Before any drafting,
read this opening and the first steps of The procedure; the rest is the
rules `sch build` places by, and `sch rules DESIGN --tile NAME` names the
one a failing tile breaks: come back here for it. A drawing is changed through the circuit file's drawing lines and
`sch rebuild --block NAME`, never by moving coordinates. Only the
current rules are here.

## Every block

The rules every tile is held to: the current rule and nothing else.

- A pin's row is its node. Every part on it goes up to a rail, down to
  ground, or out along the row. A column holds at most one part up and one
  down. A row the symbol puts a half grid off the rest -- a
  potentiometer's wiper stands 1.5 grids off its body's two pins, and 762
  symbols of the public library carry a pin an odd number of half cells
  from their origin -- is still that pin's row, and what lies on it lies
  on it: nothing is snapped away from a pin (`model.snap_pin`), a flag
  asked whole grids off it neither (`edit._off_pin`). A grid is
  still 2.54 mm wherever a rule counts in grids; the half cell is
  1.27 mm, KiCad's own 50 mil, and nothing is written off it.
- The first column past a chip's or a connector's pins stands two grids
  past the tips (`GND_OUT` in `sch/pinspace.py`, the one place that number
  is set) and belongs to whoever the count gives it to: ground takes it
  when the side has a ground bus; with no ground, a rail takes it; with no
  bus at all, the first part (or the flags) takes it. No column is kept
  empty for a bus that is not there. Past a bus, parts start `COL_PAST`
  out.
- Ground is one vertical bus in the first column, down to one ground
  symbol on the side's baseline; each ground pin runs straight over and
  joins it. The bus steps out a column only when a wire, part or flag
  already holds that one, and the build says so. A cap's ground gets its
  own symbol. Ground is never a label.
- A net that only joins two pins of one side (a module's clock out on its
  other channel's sync) runs out and back as a U. With a ground or rail
  pin between the two, the U stands a grid past the first column, that
  pin's run out inside it.
- A net on a pin of each side of one part (a two-pole spring terminal
  stands each pole on two pads, and its filed symbol puts a pad of each
  pole on each side: a WAGO 2604-3102 on a line input, pins 1 and 3
  left, 2 and 4 right, a fuse holder from pole to pole) is drawn on the
  side its parts stand on, and the pin on the other side is tied to it
  round the body. That pin's row runs a grid out; the tie turns there,
  over the body when the two pins' rows stand, taken together, in its
  upper half and under it when in its lower, a grid clear of the part's
  own text, and comes down onto
  the other pin's row a grid off that tip, a tee on its run. A pole with
  nothing else on it is tied pin to pin, the same way round. A second tie
  the same way stands a grid further out and a grid further over, the pin
  nearer that edge inside. A part number wider than the pins puts the
  tie's two columns past it; nothing else moves them out. The tie is three bends and no drawing of
  that symbol has fewer, so `one-bend` reads it: out along the row, once
  over or under the body, and onto the net past the other pin's tip (its
  row, or a run of the net already rising there); any other way round is
  still the finding. The symbol is drawn as filed, and no drawing line
  is needed. Where a part, a symbol, a flag or a wire stands in the tie's way,
  or a pin of that edge of the body is wired, the router draws it, and
  a net with a flag is the router's too, and so is a block drawn as a
  figure (a connector pair, a pass, split rails, a feed). An amplifier's output on its
  own input is its loop (the op amp rows), never this (`pinblocks._tie_round`;
  `SCH_TIE_ROUND=0` leaves every one to the router and `one-bend` names
  the bends).
- A pin left open wears KiCad's no-connect X on its tip, as KiCad's own
  symbols draw it, never on a stub a grid out: the column two grids past
  the tips is the first column's whatever the open pins beside it. A pin
  the circuit leaves open on purpose is said so (`open U1.6`): its X tells
  ERC it was meant, and a pin the library symbol hides (an NC pin) is
  drawn for the X to stand on, turned out of the body. A hidden NC pin the
  board ties to a net is drawn and wired like any pin. A two-pin part with
  one end open hangs from its node as a part to ground does, its X where
  the ground would stand; a switch's open throw is its X.
- A ganged group (neighbouring pins of one side tied as one net, nothing
  else on their rows) carries one flag, on the group's top pin: that row
  runs out to the flag, the others tee onto it a grid off their tips; on
  both sides alike (`SCH_BOX_TOP=0` lets the block's boundary pin keep it).
- Flags that stand as a group are one width. the author, 3 December 2026:
  "connector: match the widths to the longest of a group." A group is the
  flags on adjacent rows of one side of one part (pins one grid apart, in
  a run), the same kind of flag facing the same way. KiCad sizes a global
  label's box from its text and gives it no width of its own, and a name
  padded is another net, so the writer reaches the width through the face:
  a group whose names are one length is written in a fixed-width face
  (`kicad_out.flag_groups`, fontconfig's `monospace`) and its boxes come
  out identical, their far edges on one line (U1RX and U1TX on the dock
  mini's DSP_LINK: 7.47 and 7.16 mm in KiCad's own font, both 6.49). Names
  of different lengths keep the widths their letters give; no native
  label can be made wider than its text. On pins one grid apart the boxes
  meet edge to edge: that is a KiCad label's height at that pitch, not a
  spacing to fix. `SCH_FLAG_GROUP_FACE=0` writes KiCad's own font.
- A rail bus is counted like anything else. It takes the first column
  when no ground bus stands there, shares it when its line up and the
  ground's line down never meet, and otherwise takes the next column the
  count gives it. Two things that do not block each other share a column;
  a column is not claimed whole for a little use.
- Out from the pins: the ground bus, the rail buses, every declared
  bypass cap's column, then the other hanging parts in their bottom-up
  count (what a flagged row carries first; a row running on through a
  lying series part last, its hang the divider's other half beside it),
  then one flag column a side
  (never two), then every other column. A flag on a pin's own row and one
  at the end of a part's lead-in on that side share the column: the inner
  one's run goes out along its row, the node's other pins teeing onto it
  a grid off the pin, on one column when they stand on several rows to
  one side of it. The column stands on a whole grid, the next one out
  when a lying part's tip puts a box on the half grid. A drop already
  crossing the run, or a part already beside it, holds nothing: what
  the run newly takes is its extension, and a crossing is free
  (`SCH_FLAG_COLUMN_EXTEND=0` reads the whole run). Two hangs side by side
  stand the hang pitch apart, or more for the left one's text to clear the
  right one's body by a grid: a part number's line reaches past the pitch
  (powerin-12-24v's D3, '1SMA4756A' against C3; `next_col`'s `text_pitch`,
  `SCH_HANG_TEXT=0`).
- A cap declared on its pins (`bypass C1 U1.16`) stands in its own column
  off those pins, on the ground baseline, up to its own rail symbol on the
  rail row -- when the pins are on a side. On a top or bottom rail pin the
  cap tees off the pin's own column and stands back toward the chip to its
  own ground symbol, the column running two grids past the tee to the
  pin's one rail symbol (`end-pin-column`): a top pin's cap stands over
  the body, a few grids up the pin's column, not on the side's ground
  baseline and not hard against the pin. Two or more parts hanging to
  ground off one top or bottom pin's column on one side (its declared
  caps, and any other hang on that node, a clamp zener with them) share
  one tee and one row off the column, like a bus: they stand from that
  row side by side, a body and its text apart, in the order of their
  `bypass` lines, the first nearest the column (the 100 nF before its
  10 uF), each to its own ground symbol, the grounds on one line. The
  column runs on past the tee to its one rail symbol or its series part.
  They are never a staircase of tees, each a row and a column further
  out, and never stood on the side's ground baseline under rail symbols
  of their own (cdcvf2505-decoupling's C1 to C5 on pin 6, amc1300-typical's
  D3, C1 and C2 on VDD1; `end-pin-column`; `SCH_END_ROW=0` draws the
  staircase again). One cap alone tees off as above, past the body's
  corner a pitch out. With the design's `bypass near` line it hangs from
  a short branch two grids off the pin's column instead, its text away
  from the column, lifted until its ground clears the body by two grids,
  on the side whose room nothing drawn takes: the tees' own side, else
  the other (an LM3880's C1 to the left, its pull-ups standing on the
  right; `SCH_END_ONE_NEAR=0` ignores the line). On a side pin the
  second cap's line ends `beside` (`bypass C2 U1.1 beside`): it stands
  in the next column out, the pin's row running on past the first cap's
  column to its own and dropping to its head, on the ground baseline, the
  pin's one rail symbol over the first column; a third the same, past the
  second. Without the word the second keeps the row above the chip. A supply on a bottom pin (an op
  amp's V- on VCC-) is the same turned over: the column runs down to the
  rail's own symbol turned down, and the cap tees off it to the side clear
  of the inputs' parts and stands down to its own ground
  (mcp4822-double-precision's C4; `SCH_BOTTOM_TEE=0` stands the cap on the
  column again). A unit standing over its own feedback rows keeps its
  bottom pin's cap beside it instead (Later, from the drafter's look:
  `_bypass_beside`), since the tee would cross the feedback loop.
- A cap that decouples a pin to another rail, not to ground, is declared
  and drawn the same way. Its line names the pin it decouples, so the
  board places it there; the cap's end on that pin's net is its head. A
  cap from the pin's rail down to another rail (an INA326's 0.1 uF from V+
  to V-, a buck-boost's VIN to VNEG, a floating monitor's V+ to the V- it
  makes itself, that net named on the `power` line) is the decoupling
  drawing with the other rail's symbol at the cap's foot, turned down,
  where the ground would stand; it is held to no rail row. A cap from a
  chip's own supply pin on no rail (a VREG pin) up to a rail over it (the
  LTC6102's VREG to V+) hangs up to that rail in the first column off the
  pin, the rail's symbol over it, inside the flags like any declared cap.
  A supply pin on a rail the block makes (a monitor's V+ on the LOAD end of
  its own shunt, `flag LOAD out`) keeps its cap at the pin: the line names
  a supply pin, and the cap is that pin's, not the out rail's filter.
  `SCH_BYPASS_RAIL_FOOT=0`, `SCH_BYPASS_PIN_RAIL=0`, `SCH_BYPASS_MADE_RAIL=0`
  refuse each line again.
- A terminal is not a rail and wears no rail symbol (the author, 10 December
  2026: "IN is not a rail, it can't have a rail symbol buddy"). A cap from
  a flagged terminal's pin straight to ground, off the `power` line (an
  LDO's IN, `flag IN in`), is still declared at its pin (`bypass C3 U2.1`),
  and the terminal is then drawn as a supply is: the cap in its column off
  the pin, the column running up past the chip, a pull-up to the terminal
  standing up off its row, and at the top of each, where a rail's symbol
  would stand, the terminal's own flag pointing the way the symbol would
  (ldo-lp5907-3v3-reset: an `in` flag over C3's column and one over R1, "what's filed now but
  with correct flag inputs instead of the rail symbol"). One terminal, a flag at each head:
  the flags are one global net, as a rail's symbols are one net. The
  layout keeps rail symbols there, so the placer and `sch rules` read a
  rail; the sheet and the tiles write flags (`ports.as_flag`). The file's
  `power` line is untouched, and it is what the board reads; the board
  places the cap by its line as any bypass cap (`circuit._flag_rails`;
  `SCH_FLAG_RAIL=0` refuses the line again).
  Only a `bypass C bulk` cap, or a cap with no line, stands in
  the row above the chip -- and a bulk cap always has that row: a cap with
  nowhere else to go belongs there, never in the spare row. A bulk cap
  whose rail the chip has a pin on stands on that pin's run instead (A
  rail's own parts stand on its run), and on a top pin the run is the
  pin's column: the cap tees off it after the pin's own caps, under its
  one symbol, as a second declared cap does. A rail on several pins of
  one end edge (an MCU's VDDs along its top) takes it on the first of
  them its net line names (stm32l431-power-supply's C2 on pin 24;
  `SCH_BULK_FIRST_END=0` keeps the row). A rail on pins of two anchors
  (two dual op amps' supply units, both on VDD) takes it on the first
  anchor its net line names (mcp602-ina-three-amp's C3 on U1C.8;
  `SCH_BULK_ONE_ANCHOR=0` gives it to each).
- Where a declared cap stands is the design's choice, said in the circuit
  file. At its pin, as above, is right for a boxed chip: a two-sided IC,
  an MCU. Apart is right for an amplifier or a comparator drawn as a
  triangle, where a cap at each supply pin is clutter over the signal
  path. A `bypass apart` line draws every declared cap of the design
  apart; a cap's own line ending `apart` or `pin` says the other for that
  cap (`bypass C2 U2.8 pin`: the DAC beside the comparator, a box, keeps
  its cap at its pin). Apart, the supply pin carries its rail symbol and
  nothing else, and the caps stand together off the signal path, in one
  row on the tile's housekeeping baseline, in the order of their lines:
  each under its own rail symbol over its own ground, a one-grid stub
  each way, the grounds on one line, each cap a grid clear of the next
  one's body by its own text (a 100 nF beside a tantalum stands further
  off). A tile with housekeeping cells (a supply unit, an unused section:
  a chip no signal leaves, read through the passives off it to their far
  ends) runs the row on past them, the grounds level with their foot; the
  row stands beside the supply unit its caps name, before an unused
  section, so a unit's cap does not read as the spare follower's. On a
  tile without cells the caps are the row, under everything the tile
  draws and level with its left edge (`bypass-apart`;
  `SCH_BYPASS_APART=0` draws them at their pins). The
  line still names the pins each cap decouples, so the board places the
  cap by its pin either way. Without the line every cap stands at its pin.
- Pins at one place in one unit are one drawn pin, and its net carries
  all of them. KiCad's libraries draw a chip's two or three supply pins
  on top of each other and hide all but one (an ATmega's VCC on 4 and 6,
  a clock buffer's three VDDs): one pin on the sheet, a pad each on the
  board. The place is what makes the stack, not the name -- the hidden
  ones are often named by their own number or their own pad. The circuit
  file names any one of them -- or the pin by name, `U1.VDD` -- and the
  whole stack is on that net; naming two of them on two nets is a mistake
  in the file, since no drawing can keep them apart. One pin, so one rail
  or ground symbol and one wire; every number still reaches the netlist,
  so the board gets every pad.
- A split part's supply unit (U1C of a TL082, U1E of an OPA1679 or an
  LM13700) is drawn as the part files it: most are two pins on one
  column and no body, the upper pin up to its rail symbol, the lower down
  to its own. The pins are the unit; no box is drawn round them, and two
  pin names reading along the one column (an INA2180's VS over GND) are
  the filed symbol's. A unit filed with a body keeps it (a 74AHCT2G00's
  U2C). The unit's reference over its value stand beside the column,
  level with the gap between the pins' inner ends, their near edge a grid
  clear of the pin names (`scene._bodiless_unit_marks`;
  `SCH_UNIT_TEXT_GRID=0` off), on the side the housekeeping row runs on
  to, and on the other side when a cap teed off one of its pins stands
  on that one (`_unit_text_away`).
- A cap on a supply unit's top pin (U1C of a TLV9002, C1 beside it)
  stands its ground on one row with the unit's own ground: the lower of
  the two, the other stub run down to it.
- The rail symbols of one net over a chip stand on one row: a side pin's
  pull-up beside a top pin's hang runs its stub up its own column to the
  row the other's symbol makes (vco-fig33's R2 beside R1). The row above
  the chip is its own row: a bulk cap's or an undeclared cap's rail
  symbol stands at the row's height, whatever a hang's symbol of that net
  stands at (gali-s66-typical's C3 over R1's VCC), and the row stands
  clear of a side's first column where a pin hangs a part up to a rail,
  stepping left by whole pitches (pha-23ln-typical's C5 and C6 beside
  L1), and clear of every wired top pin's column, stepping by whole
  pitches away from the side that column's tees take, so the pin's caps
  tee off into room the row leaves them (ads8688-external-reference's C2
  stood on U2.2's AVDD column; `SCH_ROW_CLEAR_TOP=0` lets it). A transistor anchor's own end pin on the rail is one of the
  net's symbols over it: a base pull-up's symbol and the emitter's stand
  level, the lower stub run up (`SCH_LEVEL_TRANSISTOR=0` turns it off).
  The row is the highest one every lower symbol of the net reaches up its
  own column; one that cannot rise past a part keeps the others down with
  it, so a side never stands one net on two rows. A symbol that finds its
  room above its own head (beside another rail's symbol) makes the row
  where it stands. An LED and its resistor from a rail into the node a
  pull-up holds stand rail end up beside the pull-up, the resistor at the
  top under its symbol on the pull-up's row, the LED under it, the node's
  row at the bottom.
- The housekeeping cells under a signal path (supply units, unused
  sections) stand on one baseline: the lowest ground or reference symbol
  of each on one row.
- Easy first, ugly far out: ground, power and straight runs win; a part
  that cannot draw straight (a bridge, anything needing a U) takes the
  slot past all of them. A flying cap may lie at its pins instead
  (Templates, Flying cap).
- A crossing is free. A wire that bends more than once to reach its part
  is the finding.
- A part to ground off a signal pin on a chip's top edge (a 555's CONT
  cap, the supply pin a grid beside it) stands back beside the pin, away
  from the supply: its wire rises off the pin, turns over two grids and
  turns down into the part, its ground under it. That is two bends, the
  mirror of the bypass cap on the supply pin. This is the house way, not
  a fault: a symbol with a signal pin on its top edge leaves no drawing
  with one corner, and the hang is not a hook to straighten.
- A flag's box stands on no other net's run. An end pin's flag tap with
  every spot on its row walled in crosses a drop square and its box stands
  past it (lt6657-negative-shunt's VNEG past SHDN's ground), and passes
  its own net's pins on the edge (ina241-divider-reference's VDIV turns
  right past pin 7 rather than over pin 2's ground; `SCH_FLAG_CROSS=0`
  keeps the old spot). A path link's end on a continued input row takes no
  box: the other section's output runs along that row into it
  (`SCH_END_FLAG_LINK=0` boxes it).
- A wire never bends on a pin's tip: it leaves the tip along the pin,
  straight, for at least a grid before it turns. A corner standing on the
  tip is no junction and no short segment, and it reads as the wire
  running across the pin. The half cell a pin standing off the grid asks
  for stays as `whole-segments` has it. The grid of lead comes from
  standing the part, the symbol or the bend a grid further along the
  pin's line, never from a segment under a grid: a part lying between two
  rail symbols has each symbol a grid out from its tip; a 431's tie runs
  a grid out from REF before it rises; a tact switch standing in a
  column, its pins leaving its side, stands its tips a grid or more in from
  the column (on the column again where that grid would put it on a
  neighbour), and at the chain's far end its labels stand past it, over
  its body on a chain up to a rail and under it on one down to ground,
  never in the gap to the part before it; its rail or ground symbol
  stands on the column like every hang's, the switch standing further
  in, a grid at a time, where a label would reach the column; a bridge's
  lower row hooks back into the far tip; the
  router leaves every passive's tip straight for a grid, and only where
  no path leaves that way does it take the corner rather than a flag
  (`lead-straight`; `SCH_LEAD_OUT=0` draws the corners again).
- A rail symbol, a ground symbol or a flag stands a grid of its own wire
  away from the run it ends. the author, 3 December 2026: "rails and basically
  any connections need to sit one grid away from their wire." It ends a
  lead of its own, straight, a grid or more from the corner, the tee or
  the pin's tip before it: never on a row's corner, never on a tee, never
  on a run going on past it, never on a tip a wire leaves. The lead comes
  from standing the symbol further along its own column, as `lead-straight`
  stands it off a tip. An upright rail or ground symbol at a row's end
  stands on a riser of its own, a grid or more of vertical wire up (a
  rail) or down (a ground) from the row's end: the row is not its lead,
  however long it is. One shape keeps the row's end: a symbol a grid out
  on its own pin's stub with another net's wire two grids under it (over
  a rail), where a riser and the symbol have no room (they take two and a
  half grids), as a transformer's centre tap between its secondary's rows
  stands. A rail the block makes ends its run at the last
  column, past its caps or with nothing off it, and its symbol stands up
  that column, at the height a rail bus's would (the side's rail row, else
  a grid over the top pin row), not on the row's end (boost-tps63020-5v's
  5V_RAW over C7, battery-5v-bq2407x's 5V over U3's IN row;
  `SCH_SYMBOL_LEAD=0` stands it on the corner again). A rail made on the
  sheet stands its symbol two grids up (or down) a riser off the node's
  stub (strip-ota-3v3's VRA). The router keeps the same grid: it runs
  straight into a symbol or a flag for a grid before its last corner, a
  join lands no nearer a symbol or a flag than a grid, and a symbol
  reached by a corner off a pin standing half a grid off (an exposed pad)
  stands on the grid, the half step away from its run (hbridge-drv8876's
  U1.17 ground; `SCH_ARRIVE_LEAD=0`, `SCH_SYMBOL_ONTO_GRID=0`). A flag
  takes a spot whose last grid of approach no other part holds, where it
  has one (`SCH_FLAG_LEAD_ROOM=0`). `symbol-lead` holds both shapes;
  `SCH_SYMBOL_LEAD_ALONG=0` stops it reading a row's end as the symbol's
  lead. A lead onto an off-grid pin's tip keeps the half cell
  `whole-segments` allows.
- Chip, one series part, chip is one wire.
- Power nets are rail and ground symbols, never a boxed name.
- A rail symbol stands up and a ground down, except a rail on a chip's
  bottom pin (an op amp's V- on -15V): its symbol stands turned down on
  the pin's column, its name under it, as the datasheet draws it. It is a
  supply still, so its `bypass` line holds; `reference NAME down` is not
  needed for it (jfe150-noise-test's and jfe2140-noise-test's U2).
  A split part's power unit (an LM339's U1E, V+ over V-, two pins) is a
  chip's bottom pin the same, its caps at their pins or apart
  (`SCH_RAIL_DOWN_UNIT=0` leaves a unit's V- upright on its jog).
  `SCH_RAIL_DOWN=0` stands it up on its jog again.
- A negative rail points down wherever it stands (the author, 11/27: "negative
  rails should point down"). A rail on the `power` line is negative when
  its name says it is below ground: a leading minus (-12V, -5V, -VS), a
  trailing one (V-, VS-), or VEE, VNEG, NEG... (`place.negative_rail`);
  the `power` line carries no voltage, so the name is the test. VSS is a
  ground already, and a `reference` line says its own way and wins. A
  part from a node to a negative rail (a diode from a connector pin's net
  to -12V, a pull-down to -15V) hangs down to it as a part to ground does,
  the rail's symbol turned down under it, its name under the bar
  (`hang-to-ground` reads it; `templates.kind_at`). A cap from ground to a
  negative rail is its decoupling, not a hang. Between a positive and a
  negative rail of one block, ground is the middle (the author, 11/27: "we need
  ground in the middle of those two rails"): one ground row stands between
  the two rails and each rail's cap stands from its rail toward it, the
  positive one down from its node, the negative one up from its node, the
  connector's ground symbol hanging under the header as any connector's
  does (Templates, Ground the middle). That is the
  drawing of a block that brings both rails in (a module's power header);
  a chip's bottom supply pin on a negative rail (an op amp's V-) keeps its
  own, the cap teed off the pin's column standing down to its own ground,
  and is not changed by it. A cap standing alone (the bulk row, the apart
  row) stands over
  its ground with the rail's symbol on a jog off its head -- a grid up,
  two or three over, turned down there, the bar level with the head's tip
  -- the jog a reference faced the other way takes; the bulk row leaves
  three grids before such a cap for it (`pinblocks._neg_head`). The
  checker's `rails` reads a negative rail drawn down as right.
  `SCH_NEG_DOWN=0` stands every rail up again.
- A rail the drawing holds whole is a wire. A supply fed from another rail
  through one series part and reaching nothing but one anchor's top or bottom
  pin and the parts hanging from that node to ground is this tile's own node,
  drawn as the pin's column with the series part at its head and one symbol
  past it, and carries no name at all (`templates.local_rails`). Two anchors
  on it, a `flag` line, a pin in another block, or a fed pin on a side --
  which has a row, not a column -- make it a rail again. So is a supply
  pin fed by its own source past one series part, the source's node holding
  nothing but parts to ground (a supercap behind its resistor into VBAT):
  the chain stands back off the pin's column to its ground, a series part
  then a hang turned up. `SCH_LOCAL_BACKUP=0` keeps it a rail.
- An amplifier is drawn by where its signal enters. When the input parts
  and the feedback parts meet at one input and the other input sits on a
  quiet net (a rail, ground, a reference), the feedback parts lie on the
  signal row and the amplifier hangs below it, the wire from that input
  in line with the feedback part: an inverting stage, a summer, an
  integrator, a transimpedance stage. This is the house way, not a
  fault: a feedback part is not looped over its amplifier.
- When the signal enters the input that carries no feedback (a
  non-inverting stage, a follower), the row runs through the amplifier:
  in at that input, out along the output's own row, the feedback divider
  standing over the unit off the other input.
  A unit filed with - under + (a TL072's, an OPA2340's) is turned over,
  top to bottom, so the input its feedback or its follower's tie reaches
  is on top and the divider or the loop stands over it; the reference
  goes under the body with its value (`pinblocks._loop_over_turn`). A
  unit carrying its own supply pins on its top and bottom (an SOT-23
  single: OPA376, MCP6001, LMV321) stands as filed, its rail over its
  ground, and its loop or divider runs under it, clear of the bottom
  pin's symbol: over, the loop would cross the + input's line, and
  turned over its ground would stand over its rail. `lane U1 over|under`
  sets the side on a unit with no supply pins of its own; on one that has
  them its draw line says why it stands as filed. Only a loop into the
  inverting input turns a unit (an OTA's output tied to its + input is a
  comparator's positive feedback), only a unit with no other wired pin on
  its top or bottom (a bias, a shutdown), and not one with a part from its
  output back into the other input's chain (a Sallen-Key's cap, which has
  no row of its own yet). `SCH_LOOP_OVER=0` turns nothing.
- An amplifier's two input wires turn on one column. Where one input's
  wire leaves its row one way -- the riser up to the feedback row, to the
  summing spine, to a follower's loop, to a return's lane -- and the other
  input rests on a quiet net whose symbol stands the other way (a
  reference, ground, a rail), both turn the same distance out from the
  tips: the first column, two grids past them, where the drop to the
  symbol already stands (`GND_OUT`). The riser and the drop are then one
  vertical line through the two pins. A unit turned over is the same
  upside down, the riser going down and the drop up. Two wires that would
  go the same way cannot share a column, and neither moves: each turns
  where its own room puts it (`pinblocks.quiet_drop`,
  `inputs-one-column`; `SCH_INPUTS_ONE_COLUMN=0` stands the riser a grid
  off the tips again, a column inside the drop).
- A comparator with two outputs on its tip side (Q and Q#: AD8561, LT1016,
  LT1711) is a unit like any amplifier: a part from either output back to
  + or - lies on its row over or under the unit, output back to input,
  one rectangle, and both outputs' flags stand in one column past the
  spines (a spine crossing the other output's row is a crossing). A chain
  that only hangs to a quiet end off an input (a series RC to ground) is
  a hang, not an input of the loop. A pin tied to ground goes straight
  to its own ground symbol clear of the supply: a top pin (LATCH) two
  grids up and two over, away from the chip's middle, the symbol down at
  the turn; a bottom ground pin a grid beside a rail turned down steps
  aside two grids on its own branch while the rail stands on its column,
  and a row under the unit stands below both (`SCH_TWO_OUTPUT=0`,
  `SCH_TOP_GROUND_SHORT=0`, `SCH_RAIL_DOWN_BESIDE=0` turn them off).
- A transconductance amplifier is an op amp for drawing (LM13700's units
  A and C): a triangle whose output side carries a second pin, the
  amplifier bias input entering a grid beside the output. The output is
  the pin on the triangle's apex, the inputs are the pins on its flat
  side, and the bias pin is neither: it is a side pin of the unit, its part
  lying on its own row a grid under the output's run (the symbol's pitch,
  not a wire beside a part), its flag past it. The output's hangs stand
  past the bias row's part and flag, and a column off the output that
  crosses the bias row to reach its part is free. A unit with one pin in
  and one pin out, of a part whose amplifier unit is on the sheet (the
  LM13700's Darlington buffer), is a section of the signal path, an
  amplifier of one input: the amplifier's output runs into it on one row,
  and a part from the buffer's output back to the amplifier's input is the
  amplifier's feedback, looped over both (`SCH_APEX_OUTPUT=0`,
  `SCH_BUFFER_UNIT=0` turn them off). A logic gate's unit, or a whole
  two-pin part, is no such section.
- A chip that hands its output to another chip through series parts that
  chip draws (a reference into both inputs of the amplifier it biases,
  through a resistor each) stands beside it, the net one wire: its run
  meets the first part's free tip and the other's drawing joins the rest.
  The chip handing over stands first when its pin leaves rightward,
  whatever the file's order, so the run goes straight on into the parts
  (`SCH_HAND_SEVERAL=0`, `SCH_HAND_FIRST=0` turn them off).
- An amplifier whose output goes to another chip's bottom pin and nowhere
  else (an in-amp's REF driven by its buffer) stands under that chip: the
  pin's column two grids past the buffer's output and past its texts, the
  chip clear over the buffer's drawing, one wire out along the output's
  row and up into the pin, the buffer's own loop teed onto it
  (`SCH_INTO_BOTTOM=0` turns it off).
- Two bottom pins on one ground, a grid or two apart with no wired pin
  between and nothing on either but its symbol (an LM311's GND and
  emitter), share one branch to one symbol: the other pin drops a grid
  and runs across onto the column of the pin whose symbol stands
  straight under it, two grids under the tips at least. Each with its
  own, a grid apart, one stood lower or stepped aside on a dogleg
  (`SCH_END_GROUND_BRANCH=0` gives each its own again).
- A reference a `reference NAME down` line points down is drawn as a
  downward symbol with its name: it is the block's quiet node, drawn the
  way the file says, and is not mistaken for ground. It is the same
  symbol, pointing the same way, at every pin of the sheet. Where a `face
  PART.PIN up` line faces one part's pin on it the other way, what hangs
  there hangs up (a PNP's emitter resistor rises to the reference, the
  PNP drawn emitter up) and the symbol stands on a short jog beside that
  pin: a grid on, two over, a grid back. This is the house way, not a
  fault: the jog is what keeps the symbol one symbol, and it is not
  straightened by turning the symbol over.
- A return is as short and straight as its node allows: the feedback part
  comes down to the wire, and the junction comes to the part's row (a part
  hanging on the node's column lifts, with its rail, so the return is one
  straight wire); it steps and rises only when that part cannot lift, and
  goes round it only when the near side is held.
- A transistor stands with its supply end up and its ground end down: a
  PNP emitter up when its emitter goes to the supply or its collector to
  ground. Two transistors joined at their tails (a pair's emitters) stand
  side by side the same way up, the tail one wire across them, and what
  hangs on the tail (its resistor, a cap across it) stands down off that
  wire between the halves, each in its own column, centred; so do the
  two halves of one dual on one supply. An amplifier that reads one half
  and drives its tail or its base stands beside that half, joined by
  wires, not flags.
- A transistor's output that leaves the block (a current out of a
  collector) carries its flag in line with the pin, pointing the way the
  pin does, its name reading along the wire: it points at what it feeds
  (expo-2t's IOUT goes down into an LM13700's Iabc pin, which points up).
  This is the house way, not a fault: the flag is not turned level.
- A flag on a lone part's tip lies level. A part standing in for the chip
  (passives alone, not one chain: a generator's termination R1 under D, a
  receiver's load C1 under RXD) or a potentiometer drawn as the anchor,
  whose top or bottom tip carries a block terminal and nothing else: the
  run goes a grid on from the tip and turns three grids aside, the box
  lying at its end, its name read level, as a flag-anchor hang's flag lies
  into its foot. It turns left, the side an input comes in from, and right
  when the left is held (`SCH_FLAG_LIES=0` stands it on the tip). A flag on
  a chip's or a transistor's end pin stays in line with the pin, as above;
  a flag on a run between parts keeps the run's way.
- A part's symbol is drawn as its kind is always drawn. An OTA's bias
  pin meets the body at the output tip, beside the two current-source
  circles: that is what an OTA looks like, not a fault, and the pin is
  not moved along the body. An amplifier drawn as a triangle carries +
  and - inside it and no supply pin's name: the rail symbols name the
  supply, so a library symbol that prints V+ and V- inside the triangle
  is drawn without them (mcp41010-inverting-amp's MCP6001-OT). Nor does
  it print any other side pin's name: an OTA's DIODE_BIAS inside the
  triangle stands on the output's number at the tip, and the net names
  the pin. Nor any top or bottom pin's name, supply or not, on any
  triangle: a comparator's LATCH, BAL and STRB, and the supply names of
  one with Q and Q# both on the right, printed over one another inside
  the slopes (lm311-strobe, ad8561-hysteresis); the pin's net, flag or
  rail symbol names it, and its number stays (`SCH_TRIANGLE_END_NAMES=0`
  prints them again). The number stands beside its pin's stub, clear of
  the slope, as a datasheet prints it: a top or bottom pin that meets a
  slope too near its tip for that (an AD620's 7 and 4, one grid out) is
  drawn longer by whole grids until its number clears the slope, so the
  number is never moved by hand nor hidden (`SCH_TRIANGLE_END_STUB=0`
  draws the filed length). A number beside its stub and clear of the
  slope (a stock op amp's supply pins, a grid and a half out) stands
  where the symbol prints it, upright or turned as the symbol has it. A unit drawn as a triangle beside a boxed
  unit of the same part (a fully differential amp's, THS4551) is a
  triangle by all of this. A boxed chip keeps every name.
- A position the parts library carries nothing for is a NO PART part (a
  `NOPART-` part number): its value reads "NO PART" over the position's
  need ("NO PART" / "RF choke"); stacked over a lying part the three read
  reference, NO PART, need from the top, and so over or under a chip's
  body, stepped off it as a part number under its value is; never run on
  after NO PART on one line. That is its value, as filed: the drawing
  says the position is still to pick, and the value is not replaced by a
  guess or by DNP.
- A part's labels read reference over value wherever they stack, a lying
  part's labels over its body as well (a bridge reads R1 / 100Ω, not
  100Ω / R1; `SCH_OVER_REF_TOP=0` puts the reference nearest the body
  again). A lying part drawn to one side of its wire (an inductor's
  bumps) takes both over its body, reference over value, set off the
  wire by the body's own height, arcs measured to their bulge: the side
  the body leaves bare is the wire's own line (`SCH_ONE_SIDED_LABELS=0`
  splits them over and under again). A part's labels stand clear of its own body as of the next
  part's (text-clear).
- No wire runs through a part's labels. A boxed chip with pins on all four
  sides prints them beside its top pin; where a wire runs through them
  there (a pull-up's run up from the first side pin), they stand on the
  top pin's other side, else under the body right of the bottom pin, else
  under it left of the bottom pin, whichever nothing crosses, a wire, a
  part, or a rail symbol or flag, read with the margin `sch rules` reads
  (`kicad_out._settle_chip_text` as the sheet is saved;
  `SCH_CHIP_TEXT_CLEAR=0` off, `SCH_CHIP_TEXT_UNDER_LEFT=0` leaves out the
  last spot). Left of a top or bottom pin they end a letter past the pin's
  own number (`SCH_PAST_NUMBER_GAP=0`: as close as 2.2 mm). A lying part
  with a third line (a NO PART need, a rating) takes the side where all
  its lines stand in their own order clear of every wire, under, then
  over, before the third line dodges past the reference
  (`SCH_LABEL_BLOCK=0` off). Labels a drafter put stay.

## The procedure

Every pin of the chip either has a port leaving the block or has
components. Components are in series with the pin, or hang off it
toward a supply or ground, or both. There is no fourth kind.

For each pin, starting at the bottom of the chip:

1. Build the pin's block of connected components cleanly, off to the
   side. Series parts lie along the pin's row. Hanging parts stand
   vertical, rail end up or ground end down.
2. Move the block to the closest free zone adjacent to the pin and wire
   it straight over. One horizontal run from pin tip to block.
3. The next pin's block takes the next free slot further out from the
   chip.

Bottom first, so each later pin's horizontal run crosses only the
vertical wires of earlier blocks, never their components. If an earlier
block stands in the way of a later run, move that whole block down
until it does not.

A pin leaving the top or bottom of a symbol (a FET's drain,
the procedure turned a quarter). The pin's column is its node. A hang to
the supply the pin points at (rail off a top pin, ground off a bottom one)
stands on the column, its symbol beyond; else the column carries a series
part whose far node is only its flag, the flag at the column's end. Two or
more such parts are matching branches instead: each lies on its own row,
their flags in one column, the column ending at the outermost row (a
low-side switch's drain into three LEDs' resistors). The
rest tee off the column at rows five grids apart, on the side away from
the chip's middle (away from the pin's own flag's tap), nearest the
pin first: a hang the other way stands back toward the chip one bend from
its tee, two or more of them side by side under one row, each a column
further out; series parts lie on their row two
grids past those columns, the far node's hangs a grid past the far tip and
its flag past them; a hang the pin's way stands out from its row, the
nearest row reaching furthest, or two or more side by side under one
row, the first nearest the column (a bottom supply pin's caps). The pin's own flag taps left, or right
when every side pin of the anchor points left (a transistor's gate or
base, where its signal comes in): the drain's output leaves on the right.
A back hang beside a chip with pins on that side is lifted until it
clears the body.

A lone hang standing back off a pin that is no supply (a 555's CONT cap
to ground) never runs past a neighbouring wired pin of its edge (CONT's
VCC a grid over): where its way out would, and the other way has no pin
of the edge within a hang's reach, it stands the other way, two grids off
its column as a `bypass near` cap does, its ground under it over the body,
its text a third of a grid clear of a rail symbol beside it. The
neighbour's own lone cap tees two grids past its row, so the two branches
do not read as one line, and the short hang keeps the low one. Teed past
VCC, its run climbed beside VCC's column, over its symbol and cap, and
read as a supply rail (`end-pin-column`; `SCH_END_AWAY=0` tees it past).
Its two bends are the house way (Every block).

A transistor whose top pin is another anchor's bottom pin and nothing
else's stands under that pin, the net one wire up: a relay coil's
low-side switch, and a cascode's input device under the cascode device's
source (`templates.switch_under`, jfe2140-cascode).

A part from a bottom pin to the rail another bottom pin of the same chip
draws turned down (an AD8021's CCOMP from pin 5 to -VS, pin 4's rail)
stands on the pin's column, its own rail symbol turned down under it, as
under pin 4; rows under the unit stand clear of that room
(`SCH_END_HANG_ROOM=0`, `SCH_RAIL_DOWN_HANG=0` draw it as before).

A rail pin on the top or bottom with a `bypass` cap is drawn the same way
(gpio-in-lv's VCC): the cap tees off the pin's column and stands back
toward the chip to ground, and the column runs two grids past the tee to the
pin's one rail symbol. That cap is `end-pin-column`'s and `own-symbol`'s,
never `decoupling-row`'s: it stands over the body like a cap in the row,
and the checker read it as one.

Two supply pins on one edge (an ATmega's VCC and AVCC, a grid apart) do
not share those rows or columns: each pin's tees start past the last
pin's, so the two caps' runs never meet and the sheet never joins the two
rails. Where their caps tee off opposite ways (a DS3231M's VBAT cell to
the left, its VCC cap to the right) the runs cannot meet anyway. Two
grids apart (a level translator's VCCA and VCCB, an AD8264's VPOS and
-VS), both pins' tees stand on one row, the caps' grounds on one line,
and each rail symbol on its own pin's column two grids past its tee,
level with the other, as the datasheet draws the pair; one net on both
pins (a TCA9803's VCCA and VCCB on one 2V5) is drawn the same
(SCH_RAIL_LEVEL=0 staggers them again). A grid apart the
two names would touch: the second pin's tee row stands two grids past
the first's, and its rail symbol steps aside two grids along its branch,
up a grid of its own lead off the branch there. On its column past the
first pin's rows it ran up through the first pin's name, which is wider
than the pitch.
`end-pin-column` reads the stepped symbol as the pin's own;
SCH_RAIL_ASIDE=0 turns it off.

A rail on a bottom pin stands turned down on the pin's column whatever
stands a grid beside it: a flag there (an OPA690's DIS by -VS, an
INA105's REF by V-) steps aside two grids on its own branch, away from
the rail, as a ground or a reference turned down does (an INA128's VREF
by V-), and a row under the unit stands below the rail's name
(`SCH_RAIL_DOWN_BESIDE=0` stands them straight down again,
`SCH_END_RAIL_ROOM=0` lets the row stand close).

**A cap a pad on a stacked supply pin.** A chip with three VDD pads drawn
as one pin (Every block, above) still wants a cap at each pad, and the
board still has to put each cap by its own pad. No new grammar: a
`bypass` line names a pad, as it always has, and one line a pad is one
cap a pad --

    bypass C1 U1.4
    bypass C2 U1.6        # U1.6 is drawn where U1.4 is: one pin, two pads

Both caps hang from one tee and one row off that one drawn pin's column,
side by side, nearest first, exactly as two hangs on any end pin do; the
column runs on to the pin's one rail symbol. The lines keep the pad they
name, which is what `pcb` places each cap by, and the netlist carries
every pad, so the board can hold each cap to its own pin. One cap for
both pads is the line that names both -- `bypass C1 U1.4 U1.6` -- and it
is one hang on that same column.

The decoupling caps on the simple blocks already do this: cap under the
feed pin, ground down, one stub. led-kt0603r-3v3 is one clean vertical
block and nothing else. Extend that to every pin. Passives alone in
several such chains, sharing nothing but the rails (three LEDs, each with
its own resistor), are one block too: a column each, side by side a body
and its text apart, every rail symbol on one row and every ground on one
baseline (`templates.chain_blocks`; `ground-baseline` reads the row).

Passives alone between two rows (a termination on a pair: 100 Ω across
it at each end, a Y of two resistors to a node with its third part to
ground, a series cap on each row) are one ladder. The first two flag
lines, one direction on both, are the rows' left ends, top over bottom;
each row runs straight on through what lies on it to the receiver's flags
at the right end. A part across the pair stands in a column between the
rows, the first in the file nearest the driver. A Y's two resistors stand
in one column meeting at the centre node, the third part out from the
node and down to ground past the bottom row's end (up to a rail past the
top's), so a Y stands where its tail crosses no row. The rows stand as
far apart as the tallest column needs, a grid of wire at each end
(`templates.ladder_block`; SCH_LADDER=0 off).

Passives alone that are a divider from a rail to ground with its tap led
out through a series part to a flag (an enable divider: VIN, R1, the node,
R2, ground, R3 on to EN, a clamp from the node to ground) stand the two
legs in one column, rail over the top one and ground under the bottom
one, so the ratio reads at a glance; from the node a row runs right, what
hangs to ground off it standing down on the way, and the series part lies
on it to the flag at its end, every ground on one baseline. The bottom leg
is the first resistor from the node to ground in the file
(`templates.divider_block`; SCH_DIVIDER=0 off). Neither shape has a part
standing in for a chip, and `sch rules` holds them to the rules every
tile meets.

Any other network of passives between flags (a ripple injection RC, a
UVLO divider with its cap, a current-sense filter, a clock coupling) is
drawn as rows read left to right from its input flag. Each node is a row.
Off it, in this order: what goes to ground stands down to its symbol, a
run of parts through bare nodes in one column (a series RC hangs whole); a
part to a net that is only a flag stands up, the flag lying off its top;
a divider's top leg (resistors to a node with a resistor to ground) stands
down to the tap's own row, the bottom leg straight under it in the same
column and a part across the top leg standing beside it between the two
rows; then the parts to the next node lie on the row, and a part across
them (or across them through a node of its own) stands over the row. A
node with a flag of its own ends its row with it. Each column stands
right of everything before it, so a row passing over a lower row's end
crosses nothing; every ground stands on one baseline
(`templates.net_block`; SCH_NET_BLOCK=0 off). A part from a top row to
a rail stands up to the rail's symbol, and a cap from a rail that is no
flag straight to ground stands past the rows under its own symbol (a
buck's output fed back into VCC through a diode, its VCC cap). A network
whose only shape is such rail parts with runs down to ground (a reset's
RC, an LED's pull-up), its input on a rail, or nothing to ground is drawn
off a stand-in as before, and so is a crystal with its load caps (the
crystal lies on the row, its caps already hang off its two pins). Parts
alone from a flagged node to ground (a reset's push-button and cap, a
DAC's test load, an antenna coil with a tuning cap off each end, a sense
resistor and its filter) are rows like any other: each part stands down
off its row to its own ground symbol, side by side, the grounds on one
baseline; none lies on the row with its ground hooked round, none stands
in line under another, ground up (`hang-to-ground` and `ground-baseline`
read the tile; SCH_GROUND_HANGS=0 off). Two or three caps alone from one
rail straight to ground (a reference's 1 µF and 10 nF) are chains of one
each, side by side, each under its own rail symbol over its own ground
(SCH_CHAINS_TWO=0 off). In a block with no chip a `draw` line may name a
passive's pin or a net as where its parts are drawn from (`draw R2 C1
series-then-hang R1.1`, `draw C1 hang-to-ground VIN`): a standing
template keeps the part off the row, a lying one puts it on; a line the
rows read and do not draw (a part standing to ground named a bridge) is
said in the build's report.

A module fed from a pair of input flags through such a ladder (a mains
input: L and N in, the fuse on L, the varistor and the X cap across, a
common-mode choke, the AC-DC module) is the same two rows run on into the
module: L and N at the far left, one above the other; the fuse in series
on L; the parts across standing between the rows in the file's order; the
choke's two windings on through (a part referenced L, FL or T with two
pins a side, each level with one across); the module's two input pins on
the rows' ends; its output row on to the right through the output cap
standing down off it, the rail's symbol up a grid of riser over the last
cap's column (a flag instead on the row's end), the lower output on its
own symbol. Where the choke's windings stand closer than the parts across
need, the bottom row steps up to the lower winding a grid short of the
choke's text. A part's value of two lines (NO PART and what the position
needs) stands at its part like any value (`templates.feed_block`;
SCH_FEED=0 off).

A transformer into an amplifier's two inputs (a signal transformer ahead of
an instrumentation amplifier, its centre tap the inputs' bias return) is one
figure left of the amplifier, which is drawn as any chip, its two input pins
bare. The transformer stands left of everything the amplifier drew, primary
on the left and secondary on the right, turned over when that keeps the
rows from crossing; its upper secondary end is level with the upper input,
one straight row, and the lower end's row runs straight on, or steps once
past the tap, into the lower input. The centre tap runs a grid out to its
ground symbol between the rows, the stub's end where the row under it
stands two grids off and down a grid of riser where there is room; each
primary end runs two grids left to its flag, one above the other. A part lying between the input rows (the gain
resistor's bridge across RG, its U a row under it) whose labels a row runs
through stands them before its near end, right-justified a grid and a half
short of its tip, reference over value; `bridge` reads that side as clear
when a row of the side runs a grid or two over it. The transformer is a
part named T with two pins on its left and two or three on its right; its
primary's nets are flags alone, each secondary end one net with one input
pin, the tap on ground (`templates.input_transformer`; SCH_INPUT_XFMR=0
off).

A driver chip firing a thyristor between two flagged lines (an optotriac
and its power triac; an optocoupler's two outputs on an inverse-parallel
SCR pair) is one figure right of the driver, which is drawn as any chip
with its outputs on its right. The top line (the earlier of the two in
the flag lines) is a row over the figure and the bottom line a row under
it; each thyristor stands between them, a pair's second one mirrored so
its gate sits near the top; each gate is one row from the driver's pin,
straight unless an earlier thyristor stands across that row, then below
it; a series part on a driver's pin lies on the pin's row, and a run onto
a line turns once onto that line's row. A gate's own parts (a resistor, a
diode to its lower terminal) stand between the gate's row and the line
they return to, left of their thyristor. What stands across the lines (a
varistor; a snubber's R over its C, one column) stands in a column of its
own past the thyristors, centred between the rows. The lines' flags stand
on the last thyristor's column, over the top row and under the bottom
one (`templates.switch_block`; SCH_SWITCH=0 off).

## The page

A sheet is read as a page, set as type. Its blocks flow left to right, top
to bottom in the order their `block` lines stand in the circuit file, like
words in a paragraph, and the author changes the reading order by
reordering those lines. A row's tops stand level, and up to four short
blocks that follow a tall one stack as a column in the hole beside it.

Each block is its core (its ink, as a tile draws it, and its name) and
its tile's window. Two cores stand apart by the further-reaching window
between them and a grid: no tile shows a neighbour's ink, while the empty
pads of two windows may overlap. That is the tightest gutter, about five
grids of air. The rows break at it, as a typesetter breaks lines, for the
smallest landscape ISO page (A4, A3, A2 ...) that holds them inside eight
grids of margin and clear of KiCad's title block; of the breaks that fit
it, those whose rows are all near full (none but the last more than a
tenth short), then the one that fills the page's proportion best. Then
the glue: the gutters of a row stretch evenly to its width, up to ten
grids more each, and the gutters between rows up to eight; what is left
centres the row and the drawing. A row that comes down beside the title
block fills only the width left of it. The sheet's paper and where the
drawing stands on it are written to `kicad_frame` (`blocks.lay_page`).
When the drawing misses the next smaller page narrowly, or one block
alone is too big for it, the build and `sch pack` say so.

A block's name stands a grid over its window, left with its ink, bold at
twice a pin's letters; the names of a row stand level. It is written from
the layout's blocks each time the sheet is, and stored nowhere: it comes
back through `sch pull`, `sch edit` and `sch rebuild` because it is drawn
again where its block now stands. Neither a tile nor `sch look` shows it,
so a name changes no signature; the sheet's own picture and PDF beside
the design show it, on the whole paper with its frame, as KiCad prints
it. A part no `block` line names is a block of one, named by its reference
already, and carries no name. No frame is drawn round a block: drawn, the
frames of blocks of unlike size made the holes between them the loudest
thing on the page.

A block whose figures (pieces nothing passes between) stack taller than
wide on the shelves takes the shelves' row width that sits best on a
landscape page, when that is a clear gain (`blocks.arrange`; the dock's
OTG went from three over one another to two beside one over one;
`SCH_FIGURES_SQUARE=0` keeps the plain shelves). Three or more anchors
that are one part, each drawn alone (three RGB LEDs, a row of faders),
stand as a grid in refdes order, every cell one size and every row full,
so three alike LEDs stand in one row, not two over one (`pinblocks._grid`).
A tile with a supply unit
or a housekeeping row keeps the plain shelves: that row stands under the
rest by its own rule (Last, below).

Nothing moves that nobody asked to move. A fresh `sch build` lays the
page; a sheet that exists keeps its arrangement through every build,
`sch rebuild --block` and `sch edit`. A block those add or draw again is
set beside what is kept: the spot on the smallest page first, then one
beside or under the block it follows in the circuit file, then the one
that fills a landscape page best; a rebuilt block goes back where it
stood when it still fits. `sch pack DESIGN` sets the page out again by
these rules, each block moved whole as `sch edit "move NAME DX DY"` moves
one, its symbols keeping where they stood off their pins, so a block's
tile draws the picture it was signed on and its signature stands. A tile
that showed a neighbour's ink before shows it no longer, and is open
again. A run the router laid from one block onto another's rail is cut,
and that pin takes a symbol of its own; pack names the run, and the
edit's check counts the symbol (`--force` accepts it).

`sch pack DESIGN --figures` also sets a block's figures out again inside
it, each whole, six grids apart by their ink (near ones count as one
figure: a bypass cap standing over its own symbols inside its chip's
drawing is the chip's), choosing the fewest blocks that reach the
smallest page. A pasted block keeps its library's arrangement until then
(the dock mini's CHARGE stood its cell connector under the charger). Each
such block's tile shows a new drawing and is open until the drafter
looks; without the option, pack says when it would reach a smaller page
and which blocks it would redraw.

## Templates

The ones on the reference sheets, named by shape:

**Hang to ground.** A part standing vertical from the pin's row down to
a ground symbol. usb-c R1/R2 on CC1/CC2, expo-rail R3, C3, R1; node-board
R1/R2. Grounds of neighbouring hangs share one baseline y -- the ground
symbols on usb-c are all on one line, and that line is what makes the
sheet read as level. Off a chip's top pin (a backup cell on VBACK, a cap
on a pin whose net is no rail) the part stands back beside the pin's
column, teed off it, its ground down, as a top pin's bypass cap does;
`SCH_END_BACK=0` stands it straight on as before.

**Hang to rail.** The same shape upward: a pull-up standing to its
supply symbol. stepper R4 on ENN is the one the placer gets wrong (it
lies flat with the symbol off to the left; `face` already names it).

**Bypass.** A cap declared on the pins it decouples stands in its own
column off them, ground below, its own rail symbol above (below).
Only a `bypass C bulk` cap stands in the row above the chip. A cap the
file draws apart (`bypass apart`, or its own line ending `apart`) stands
in the caps' one row under the tile instead, its own rail symbol over it
and its own ground under it, the supply pin carrying its rail symbol
alone: an amplifier's or a comparator's caps, off the triangle's signal
path.

**Series then flag.** A part lying along the pin's row, the flag past
it. stepper R3 on PDN_UART; node-board R3 into SW1. A second part lying
on past the first, the node between them flagged, stands two grids off
the first one's tip, so each tip leaves straight for a grid and the flag
tees between them on a lead of its own (battery-soft-power's EN between
D3 and D4; `lead-straight`, `symbol-lead`; `SCH_CHAIN_TEE_LEAD=0` lays
it a grid on, the tee on the first tip).

**Series then hang.** A part lying along the row, a second standing down
from the far end. node-board R5 then D4 to ground: one clean vertical
block, the LED template.

**Twins.** Two chains of the same parts on two neighbouring rows of one
side (one or two grids apart, no row between: a USB pair's two series
resistors, a CAN bus's split termination, a termination's two matched
halves) stand column for column: each part over its twin, the upper's
labels over it and the lower's under it, so nothing stands between the
rows; the shorter chain runs on in wire. The pairing goes out from the
pins while the parts are one part number and value. Where a row a grid
outside runs on past them there is no room for a label outward, and they
lie apart as before (lfo's R7 and R8, VREF's run a grid under SQ). Two
twins off a chip's pins to one node of their own meet on one wire a grid
past their far tips, a hang off the node standing from the lower row's
end down (tja1145-driver-symmetry's R1 and R2, C1 to ground); a flagged
row's tee stands where its twin's does. Passives alone, two twins from
the two rows to one node that carries nothing else but its flag meet the
same way, the flag lying off the wire's middle
(fin1019-driver-dc-test's RL/2 halves to VOS,
ds90lv011a-full-load-dc-test's legs to VTEST). A node on a rail is not
theirs: each part to a rail keeps its own symbol. `SCH_TWINS=0` lays a
side's series parts one past the other again, `SCH_TWINS_JOIN=0` leaves
the node to the router, `SCH_LADDER_TWINS=0` reads a passives-alone pair
as a series part and a rung.

**Series hang** (`series-hang`). The whole chain stands in one column
off the pin, one part under the other: the pin's run goes out along its
row to the first part's near pin, every part stands, the far end lands
on its ground (or rail) symbol. No part lies on the row and nothing jogs
between them. `draw R2 D1 series-hang U1.23` names the chain from the
pin out. Every build stands it the same way, `sch build --fresh` and
`sch rebuild --block` alike (`SCH_FRESH_SERIES_HANG=0` leaves a fresh
build's chain where the placer stood it): the first part's near tip a grid
off the row, the row turning down (up) a grid before it, since a wire never
bends on a pin's tip (`SCH_CHAIN_LEAD=0` puts the tip on the row); the
column starts at the first column (Every block: it is the first part's on
a side with no bus) and steps out until the chain adds no short, overlap,
bare pin, vocabulary finding or failed drawing rule naming its parts
(`SCH_CHAIN_FIRST_COL=0` starts it four out, `SCH_CHAIN_RULES=0` reads no
rules). Of those columns the first whose far end stands on its own symbol,
a short straight lead off the tip, is taken; with none, the first
(`SCH_CHAIN_FOOT=0` takes the first). With no column the chain stays where
the placer stood it. Under `ground level` the chain keeps the placer's
hang, its ground on the anchor's one baseline, fresh and rebuilt alike. A
part whose two chain pins stand a grid apart along the column (an SPDT
switch through its common and one throw) steps the column there: the parts
under it stand on its lower pin's column, each wire straight.

A rebuild drops the parts a `draw` line names and places them again over
the drawing that stays. New parts that meet only parts standing where this
build's placer put them, and each other, keep the placer's spots together,
their wires with them, so a rebuild over a fresh drawing gives it back
(`SCH_REBUILD_TOGETHER=0` reads each new part against the standing parts
alone, and two that meet go to `where`).

**Bridge.** A part across two adjacent pins. On a one-grid pitch no
two-terminal part meets both pins straight -- the part is longer than
the pitch -- so something bends whichever way it turns: standing, its
ends land on the neighbouring pins' rows; lying, one wire U-turns to
the far end. stepper C5 across CPO/CPI lies flat, past everything, the
lower pin's wire looping under it. The lower row runs on a grid past
the far tip, turns to the tip's row and comes back along the pin into
it: a wire never bends on a pin's tip, and the part keeps the slot past
everything rather than standing where neither lead leaves straight
(adm232a-typical's C1 and C2, ina128-bridge's R5). The symbol is not
changed for it.
A crystal with its can on ground (Crystal_GND24's pins 2 and 4) is the
same bridge: it is placed by its two signal pins, and each case pin
takes its own ground symbol (5p49v6965-crystal's Y1; `SCH_CASE_PINS=0`
reads it in pin order again).

**Bridge between the rows.** A part across two pins of one side whose
rows stand at least its length and a grid apart, no row between them,
when another part sits on a net it spans (a series resistor into each
pin): there is no slot past everything, so it stands upright between
the rows in the side's first column, the side's parts past it. Its lower
tip lies on the lower row, its upper tip one straight lead up to the
upper row, a junction on each; both rows run straight. The junction on
the lower tip is the tee the datasheet draws, and `clear` allows it
there. An input filter cap across IN+ and IN- behind a resistor on each
(acpl-c79a-differential-input's C1, amc1300-decoupling's C5).
`SCH_BRIDGE_UPRIGHT=0` lays it flat as before.
Rows nearer than its length and a grid hold no part standing between
them: a lead would bend on its tip or the body would sit on a row. One
grid apart it lies flat by Bridge, the lower row's U (a charge pump's
flying cap across CAP+ and CAP-, lm2665-doubler's C1); two grids apart it
lies flat on the upper row, the lower row running straight out under the
body a grid past the far tip and back along the pin into it (a resistor
across an optocoupler's LED pins, lnk304-low-side-buck-led's R1).

**Bridge between the rows, by a jog.** The same bridge -- another part on a
net it spans, so no slot past everything -- where the rows stand nearer than
its length and a grid, or one net sits on several pins of the side (a FET's
three sources): the outer row (its net on one pin, every pin of the other net
on the far side of it) jogs away from the other a grid off its pin (two past a
net's tie of several pins), to the longest bridge's length and a grid from the
other row, and the bridges stand upright between the two, as above, each row
straight from the jog (from the pin) past them. A net on several pins is the
row its run leaves along: the pin a part of its own lies on, else the one
nearest the outer row. A part with a third pin beside its lower tip (a zener's
NC pad) stands a grid up, its lower tip a grid of lead off the row. The gate
clamp and hold cap across a P-FET's gate and source, the source's run going on
through the reverse diode (powerin-protected-rail's D2 and C2 on Q1): the gate
row jogs down so the two read across source and gate. Laid flat past
everything they reached the FET through a GATE and a SRC box each; hung off
the gate row with their feet wired back, "D2 loses its meaning" (the author,
12/10). On that far row a flag the net leaves by stands up off the run by the
chip, in the jog's column, away from the jogged row, not tapped out mid-row
past the bridges; the far row's series parts lie before the jogged row's
columns, their own flag a grid off the last one's end, so the run ends inside
those columns and a part standing up off the jogged row (R6) crosses nothing
(the author: "vin and f1 can prob scoot all the way inside r1 r6 c1 column"). The
checker reads a jogged row as the pin's row: one turn within two grids of the
tip, a bridge standing upright on its net (`Side.jogged`;
`SCH_RULE_JOG=0` reads the pin's own height). `pinblocks._row_jog`;
`SCH_BRIDGE_JOG=0` lays them flat as before.
A bridge's two ends are wires to the anchor's pins: `bridge` fails one that
reaches its pin only through a flag, and `flag-terminal` fails a flag inside
a block on a net that is no terminal and leaves for no other block (a net
between two of the block's anchors keeps the boxes islands joined by flags
allows it), and a piece of passives on a net that is no `flag` line's
terminal joined to the anchors by a box. `SCH_RULE_FLAG_TERMINAL=0` reads no
flags.

**Bootstrap cap.** A bridge from a switching chip's switch pin to its
neighbour (BOOT or BST to SW), the switch net running on to the
inductor, stands upright on that run before the inductor, as the
datasheets draw it: its switch tip on a straight lead from the run, its
other tip away from the switch row, the near tip one grid past the
neighbour's row. The neighbour's row runs out to two grids short of the
cap's column, turns past the cap's far tip, crosses a grid past it and
comes back along the pin into the tip (the hook). The pins are one or two
grids apart and the cap three grids long, so it does not stand between
the rows with each lead straight. Lying flat on the row between two rows
two grids apart, its plates (0.8 grid each side of its line) come within
0.2 grid of both rows and the switch run passes through its text; lying
on the neighbour's row past everything (Bridge), its loop rode the switch
row through the inductor (buck-ap63203-3v3). Rows one grid apart:
lm2841-buck-5v, tps563206-simplified; two: tps92200-ir-1led-d2.
`output-filter` reads it and `bridge` leaves it (`templates.is_bootstrap`,
`pinblocks.output_filter`).

**Bootstrap cap across the body.** The same cap where the chip's symbol
has BOOT on one side and the switch pin on the other (a symbol filed in
package order: the LMR16030's BOOT is pin 1, SW pin 8). It lies level
over the body, on a run that goes round the body as the tie of a net on
a pin of each side does (Every block). BOOT's row runs a grid out, turns
up there and goes over the body to the cap's near tip. The cap lies
centred over the body on the nearest whole grid, its labels over it, its
body a grid clear of the chip's own text; the level row stands no higher
than that asks. The row above the chip (a bulk cap, or one no `bypass`
line places) stands over it. From the cap's other tip the run goes on
level and comes down onto the switch row, a tee on it, before the catch
diode and the inductor. The landing column follows the order out from
the pins: with a ground or rail bus on the switch side it is two grids
past the last bus, outside the bus and inside the side's first hanging
part, so ground keeps the first column and the run down crosses no
ground pin's row; with no bus there it is a grid off the tip, as the
tie's is. Where something stands in that column the run lands in the
next one out that is clear, and BOOT's row turns up a grid or more
further out the same way, past a rail bus whose symbol stands beside the
chip. The switch row runs on past the tee unchanged, and the net wears
no flag. The feedback divider's top resistor stands outside the run,
which does not cross it. It is always over the body, never under: the
chip's grounds stand below. buck-lmr16030-12v's C3 on U1.
`output-filter` reads it and `bridge` leaves it
(`pinblocks.boots_across`, `pinblocks._boot_over`; `SCH_BOOT_OVER=0`
lays it flat on BOOT's row, past everything, as before).

**Bridge across two end pins.** A part across two top pins of one
anchor, or two bottom pins, whose columns stand at least its length and
a grid apart, each net holding the pin, the part and at most its flag: a
current-sense amplifier's shunt across IN+ and IN- (ad8418-typical's
R1). It is the Bridge between the rows turned a quarter, as the
datasheet draws the shunt: it lies over the chip (under it, on the bottom
edge) three grids past the tips, between the two columns, its near tip on
the outer column, the tee there, its far tip one straight lead to the
inner column. Each column runs straight on from its pin past the row to
its net's flag two grids out, the flag standing the pin's way. It is not
stood in a side's outermost column: the pins are columns, not rows, and
standing there each column would bend twice to reach it. A run passing
straight through a tip, split there into two wires each ending on the
pin, is that tee, not a corner on the tip (`lead-straight`;
`SCH_LEAD_THROUGH=0` reads it as a corner). The junction on the outer tip
is the tee the datasheet draws, as on the lower tip of the Bridge between
the rows: `clear` and `junction-clear` allow it there, on either bridge,
when the other tip's one straight lead ends on a join of its own net
(`SCH_CLEAR_END_BRIDGE=0` holds it as a junction on a tip). A grid of wire
before the tee would set the part off its column and bend each lead.
A tip stands on a column only where that column runs on past it to a
flag: a column that ends at the part (its net holds no flag) turns a grid
short of the tip, so the lead leaves the tip straight (`lead-straight`).
The outer net flagless and the inner one flagged, the far tip takes the
inner column and its tee, the near tip a grid in from the outer one. Both
flagless, the part lies a grid in from each column; with no room for that
(columns nearer than its length and two grids: a charge pump's flying cap
across C1P and C1N, five grids apart and four long, hp-lpa4722's C4) it
hangs in the outer pin's column, one straight wire from the pin into its
near end, and its far end runs a grid on, turns and comes back to the
inner column, its text on the outer side. On the outer tip with nothing
past it the wire turned on the tip (`SCH_END_BRIDGE_LEAD=0` draws that).
`SCH_END_BRIDGE=0` leaves the part to the spare row.

**Bridges sharing a pin.** Two or more bridges from one pin of a side,
each to a pin of its own (a key matrix's keys from one SEG pin to a DIG
pin each), are a comb. Each tooth lies on its own pin's row, that row
running straight into its near end; the shared row runs on past every
tooth and drops into each far end with one bend. The teeth step out from
the chip, the row nearest the shared row first, so each row passes under
(or over) the teeth before it and no drop crosses a row; a body that stands
out the far side of its row (a push button's plunger) is turned over onto
the shared row's side. Each tooth row's flag tees off at an x of its own,
away from the shared row, the flags side by side on one row past the last
tooth row. Laid end to end on the shared row, each one's run went through
the teeth before it onto another net (ch455-seven-segment-4-keys).
`SCH_BRIDGE_COMB=0` lays them end to end as before.

**Bridges across one pin pair.** Two or more bridges across the same two
pins (a flying cap and the spare position beside it) are a ladder: the
parallel caps a datasheet stands side by side, a quarter turn. The first
lies by Bridge; each next lies flat over the last, its tips over the
first's, a grid clear of the last one's labels, its labels over it. The
upper row tees up a grid before the first one's near tip into each near
tip; the lower row's hook rises on past the first one's far tip into each
far tip. Laid one past the other, the second's runs went through the
first's body and its own U (lm7705-evaluation-board's C11 and C12 across
CF+ and CF-). `SCH_BRIDGE_PARALLEL=0` lays each past the last as before.

**Flying cap.** A two-pin part across two pins of one chip flies when each
of its two nets holds that chip's pins and parts across them, and nothing
else: a charge pump's flying cap, the caps of a pump chained pin to pin, a
cap across an input pair. It may lie at its pins instead of past
everything: across two rows of one side it lies flat on the upper pin's
row, past the side's buses and before every other column and flag of the
side, and across the body it lies under it (Under the body).
The nets alone say what flies (`templates.flying`): no pin or net name is
read, and a `flag` line on either net changes nothing. At the pins the
upper row runs straight into the near tip; the lower row runs straight on
a grid past the far tip, turns to the tip's row and comes back along the
pin into it, or the far tip drops in one bend onto a lower row running on
to its flag; there is no U under the part. A net that leaves the block
runs on past the part to its flag in the side's flag column. The labels
stand together over the body; where a run stands a grid or two over it,
under it or before its end. The part is in no count of the side's columns
(`order-out`), and `ugly-far-out` and `bridge` read it at its pins
(`pinrules.Tile.at_pins`). One that lies neither at its pins nor past
everything fails `order-out` or `ugly-far-out` with what stands before its
far end. With no other column or flag on its side the two drawings are
one, and Bridge reads it. The placer draws a flying part by Bridge, past
everything, and both drawings pass.

**Feedback across the chip.** Two or more parts, each across a pin on a
chip's left side and a pin on its right, no two across the same pair and
the chip no amplifier unit: a stereo amplifier's two feedback resistors,
each from a channel's inverting input to its output (hp-lpa4722's R2 from
INL- to OUTL, R4 from INR- to OUTR). Each is its channel's feedback and is
drawn as the op amp's feedback row draws one, turned to a chip whose output
is across it: it stands off the input's row as an input stack, in the input
part's column on a row of its own, one riser off the node, its far end the
output's flag in the side's flag column (the output is across the chip, so
the flag is its name there). The two input parts are Twins column for
column whatever quiet row stands between them (a + input's run to the
ground bus), the upper's labels over it and the lower's under it, and the
two stacks mirror each other about the rows between: each stands away from
the other channel's row, not by the chip's middle alone. One circuit drawn
twice. Read as bridges past everything, the first lay past the side with a
loop back over its input part, three bends, which `one-bend` passed only
because a bridged row's wires are excused as the bridge's U; the second lay
past that, too far for a wire, and its input went out as a pair of flags.
The pin a part stands off is the one whose node carries another part (the
input part). One such part alone on a chip stays a bridge. Where a bare
pin's flag is tucked in on the side, the input part and its stack go inside
with it, so their flags share its column. `templates.cross_feedback`;
`SCH_CROSS_FEEDBACK=0` reads them as bridges again, `SCH_CROSS_TWINS=0`
holds the input parts' twinning to neighbouring rows, `SCH_CROSS_INSIDE=0`
lays them past a tucked flag.

**Under the body.** A part across one left pin and one right pin of
the anchor, each pin flagged, or a flying cap (above): it lies flat under
the body, between the two pins, and each end comes up to its pin's run a
grid past the tip in one bend; the flags stay on the rows. A current
transformer's terminating resistor across its secondary (cst2010-typical's
R1 across pins 2 and 4). On a net with no flag the run is the wire's first
leg along the pin, and the bend after it is the one bend (`bridge`,
`one-bend`). The part is in no count of either side's columns.

**Side pin to end pin.** A part across one side pin of an anchor and
the same anchor's top or bottom pin: a triac's gate resistor to A1, an
SCR's gate resistor or diode to its cathode (fod4216-hot-line's R2,
fod4216-inverse-scr's D1, R2, D2). It is not a bridge across the driving
chip's rows and does not go past everything: it draws between its two
nets, standing off the side pin's row to the end pin's run, or lying on
that run with the side pin's row coming down to its tip, each tip
straight or one bend. `SCH_SIDE_TO_END=0` reads it as a bridge again.
The placer draws it so: the part stands in a column off the side pin's row
(a leg of the row's node, or past a rail's run when the row is the rail the
anchor makes: an LM317's R1 under its VOUT symbol, never a second one), its
near tip on the row, its foot a grid short of the end pin's node row. The
end pin's run goes out along its axis to that row and along it to every
foot, each foot dropping onto it; the row is two grids past the tip at
least, and the end pin's own column, when it carries more, tees past it. A
lifted GND pin (a 78xx current regulator's IO) takes every part from VI or
VO this way, the caps and R1 each standing between its row and the node
row, the node's flag at the row's end. A chain from the side pin to the end
pin, each node between holding only its two parts and a flag (a charger's
R3 to BAT, R1 on to ADJ), stands in the one column, the flag tapped off a
grid out. The end pin's one hang to a supply goes on down that column past
the row when it points away from the body (R2 from a bottom ADJ to ground);
toward the body (from a top ADJ) it stands back off the row in the next
column, so no ground stands over its part. Only from a rail the anchor
makes: from a rail it is fed, the part is the end pin's hang to that rail.
A transistor takes the same template (a diode from base to emitter between
the base row and the emitter's node row). A `series-hang` line naming the
chain asks the same column. `SCH_SIDE_END_DRAW=0` leaves them to the bridge
and hang readings.

**A pot wired as a rheostat** (its wiper on one end's net) is placed by
its two ends: it stands along its track in its column, the wiper beside
it on its own net (ht7533-raise-resistor's R2). `SCH_RHEOSTAT_ENDS=0`
reads it in pin order again.

**A pot on its wiper.** A potentiometer whose wiper is on a side pin's
row, one end on a rail and the other on another net (a gate held by a pot
across a floating supply, the gate-charge test's current source): it
stands across the row at the row's end, its two ends in one column, the
wiper's tip ending the row. The rail end runs straight to its symbol on
the first whole grid a grid past its tip (the ends stand a half grid off
the rows). A part from the same row to the anchor's own top or bottom pin
(the hold cap from the gate to the source) stands off the row between the
pin and the pot, toward that pin; where the pot's other end is on that
pin's net, it runs a grid past the caps' feet to the pin's column, each
cap's foot dropping onto it, and the column's own tees tee off its last
leg. `SCH_POT_STAND=0` draws the pot as any hang.
A reference's trimmer is this pot: its ends on the output and ground, its
wiper on TRIM (ad586-fine-trim's RV1, max6350-trim's R1). It is placed by
its wiper and its supply end, so it hangs from TRIM's row whatever its pin
order, and never stands as a node's leg. Its other end goes to its net: a
tee off the output's run when the output is a row of the same side, a flag
when it is across the chip. Under `ground level` its ground drops on down
its column to the ground line; without it its ground stands on the
side's baseline when that is lower than a grid past its end, level with
the other hangs' grounds (`SCH_POT_BASELINE=0` stands it a grid past the
end). Its column is its two ends': standing inside the side's flags on a
row of its own, it crosses no flagged row, and its other end's tee onto
the output's run is its own net's join (`order-out`). `SCH_POT_WIPER=0`
reads it in pin order (across two sides, a bridge).

**A pot inside a divider.** A pot whose two ends sit on two signal nets
and whose wiper is on an input (a divider from +REF through R2, the pot
and R4 to -REF, its wiper into an op amp's - input: max6250-bipolar's
RV2) stands across the input's row the same way, its two ends in one
column, the wiper's tip ending the row; `row-is-node` reads it so.

**A pot as a divider on a row.** A pot fed at one end along a row, its
other end on a quiet net (ground, a rail, a reference) and its wiper
leading the signal on (a volume pot, a gain pot ahead of an amplifier's
input) is the divider a datasheet draws: it stands, the fed end up and
the quiet end down. The row comes in over the fed end and turns down
into it, a grid of lead; the quiet end runs straight down to its symbol;
the wiper leaves to the right and its row runs straight on from the tip
into what it feeds, so input to output reads as two rows, the knob
between them (strip-ota-3v3's RV4, POST through C11 into its top end,
its wiper on to the pan). Lying on the row with its wiper up, the wiper's
row climbed a grid and turned, and a lead part on a whole grid stood a
half grid off the pot's ends. In a block of passives and pots alone it is
drawn by `templates.pot_rows` (`pinblocks._pot_rows_block`);
`SCH_POT_DIVIDER=0` leaves the block to the stand-in. A pot drawn as an
anchor, its wiper feeding a chip through the series part the chip draws
(strip-ota-3v3's GAIN: RV1's wiper through R8 into U1B's + input), is the
same drawing: it stands, and the wiper's row is the series part's row, one
straight line into the input. The face line the hand-off writes for the
wiper (`face RV1.2 right`) is one the standing pot keeps, so it no longer
lays the pot down (`SCH_POT_FACE_KEPT=0` lays it again), and its feed lies
on a row into the top end, the flag at its far end, not stood up the top
pin's column (`_pot_fed_row`; `SCH_POT_FED_ROW=0` stands it there again).

**A pot across two rows.** A pot whose two ends sit on two rows and
whose wiper is on a quiet net (a pan pot: each end on one bus's row, the
wiper to ground) stands between the rows in a column, as a part across a
ladder does: its ends each two grids of straight lead off their row, the
wiper out to the right on a dogleg, two grids past its tip (the first
column) and a grid down to its symbol, clear of the lower row. The two
rows may leave one node through a part each (the pan's two feeds off the
volume's wiper): the upper row runs straight on from that node, and the
lower row leaves a column dropped from it a grid short of the two parts.
The series parts on the two rows lie twin over twin, the upper's labels
over it and the lower's under it, and each row ends on its flag, the row
whose flag the file names first on top (MIX_L over MIX_R). Every ground of
the block stands on one baseline. Off a stand-in the two feeds and the
volume's cap went to the spare row and the rows hooked round
(strip-ota-3v3's PAN). `SCH_POT_ACROSS=0` refuses it.

**One above, two below.** A divider: a series part above the node, two
parts hanging below it, the cap parallel with the lower leg off to the
right and level with it. Grounds aligned; the two resistors in one
column. expo-rail's R12 then R13 was the upper half of this until R13
was read as the servo's return (below).

**One above, two below, one leg up.** The same fork when a leg
goes to a rail instead of ground: the series part stands from the
pin's run to the node, the ground legs hang below it in the column and
out, the rail leg stands above the node in a column of its own, its
head at the hang row above the pin rows and its symbol over that. The
sustain ladder on output-board: R13 from the jack's tip, C17 down,
R14 up to +3V3, SUS leaving on the node row. Before the placer
stopped at the series part, called it series-then-flag, and R14 and
C17 became an island with a second flag.

**A part reached through a series part never starts a chain.** The LED
past its resistor, a fork's legs: the survey names the pin they serve
and the series part between (`draw:` in the report, `via`), and the
chain from that pin draws them. Two chains from one pin, one started
from the wrong end, dropped both (D1 on output-board).

**Rail to rail.** A part lying flat between two supply symbols, both
standing up, each a grid out from its tip along the pin's line so the
lead leaves straight. usb-c D1 and node-board D1 between VBUS and +5V.
When one of the two rails is a rail a top pin of the chip runs its column
up to, the part lies beside the top of that column instead: its end on
the pin's rail a grid of straight lead off the column (two where its text
would stand on it), joined at a dot where the pin's symbol stood, the
symbol two grids up the column over the dot, the other end's symbol
standing up a grid out along its pin, level with the pin's. It lies on
the side the column's tees do not take (away from the body's middle when
nothing tees off), or the side a `face` line names, and a step up the
column when its text would reach the last tee's row: PANEL, D1, the dot,
VIN over it and U1 pin 1 under it (lt3652-solar-lead-acid-12v;
tp4056-two-leds-rcc's R1 from VIN into VCC on pin 4). Where nothing
clears, it keeps the row (`SCH_R2R_COLUMN=0` keeps it always).
A block of nothing but parts rail to rail (a diode OR onto one rail: D1
from VBUS and D2 from 5V, both onto VMCU, battery-soft-power's SUPPLY)
is one figure drawn row under row, the first in the file on top: like
ends in one column (the `face` lines say which end is left), each row's
two symbols standing as above, level with each other, and each row as
close over the next as its text and symbols clear by a grid. Two of one
part and value are Twins: the upper's labels over it and the lower's
under it, so nothing stands between the rows but the lower's symbols
(`SCH_R2R_ROWS=0` lays them apart, the anchor's symbols on a bus and a
run as before).

**Series part into a rail.** A two-pin part that carries a rail the block
makes (`flag +12V out` on a power net) in from a pin -- an inductor or a
fuse, a boost's diode, and a series diode off a connector's pins whose net
holds nothing but those pins and it (a module's reverse-polarity Schottky,
one per rail of a Eurorack header) -- lies on the pin's row, the row's
other pins of that net teeing onto it a grid off their tips. The node at
its far end runs on as the rail's row: the rail's caps stand down off it
at the decoupling pitch to the ground baseline, each to its own ground,
and the row ends in the rail's one symbol. The caps share the row and its
symbol: they are the made rail's own parts, not decoupling, so none takes
a rail symbol of its own (the Output filter of The buck, below, is this
template off a switch pin). A positive rail's symbol stands up over the
last cap; a negative rail's row goes on past the last cap and its text
(three grids at least, `pinblocks.neg_past`) and ends in its symbol turned
down, a grid under the row, since a cap stands down under the last
column. On a connector the rows keep the order its pins have, so a
header with +12 V on its top pins and -12 V on its bottom ones draws
+12V above and -12V below (powerin-eurorack-10p), and every row's series
part lies in one column, the first one's, its caps one column past it,
each row's run leaving from its net's pin furthest from the middle of the
connector's pins (pin 10, not 9, for +12 V), the others teeing onto it, so
the rails' rows stand as far apart as the header allows (`templates._outer_conn_pin`): a
row over another's caps hangs its own caps a grid under itself, each to
its own ground above the lower row, rather than down across that row to
the baseline (`pinblocks._hang_under_row`; `SCH_SERIES_RAIL_COLUMN=0`
steps each row out past the last, its caps on the baseline). Stepped,
the upper rail's part and caps stood past an empty run, the two rails'
columns apart. `output-filter` reads it; `SCH_FILTER_SERIES_DIODE=0`
leaves the diode a hang.

**Ground the middle: a positive and a negative rail in.** A connector
that brings in a positive rail and a negative one, each through a series
part with one cap to ground and nothing else on the tile (a Eurorack
header: +12 V and -12 V through a Schottky each), is drawn with ground in
the middle, as the author marked it up (11/27): "let's get caps under the main
rails, ground hanging down off the connector like it would from other
connectors, middle line goes out to join caps!" Each series part lies on
its outer pin's row and the row ends two grids past it, on its cap's rail
tip: that node is the rail's, and its one symbol stands there, the
positive rail's straight up over it, the negative rail's straight down
under it. The two caps stand in that one column, stacked between the
rows: the positive rail's hangs down from its node, the negative rail's
stands up from its node, toward each other. The ground row is the row of
the connector's ground pin nearest the rails' middle that falls between
the caps' ground tips: it leaves the connector's ground bus there (that
pin's run, the bus up and down and the row out meet in one junction) and
runs out to the caps' column, where it ends on their ground tips. The bus
itself is any connector's: one bus in the first column through every
ground pin and on down past the header to one ground symbol under it,
crossing the negative rail's row (a crossing is free); no ground symbol
stands on the middle row, and each rail has one symbol.
the author's exception (11/27: "I know this breaks our 'one cell from pins'
but we can make an exception"): the stacked caps' tips stand on their
nodes and on the ground row with less than the grid of lead Every block
asks (a wire never bends on a pin's tip, a junction stands a grid off
one). Two caps of length L between rows S grids apart leave S - 2L grids
of lead; on a 2x5 header, rows 10 and 1 nine grids apart and an 0805's
four-grid symbol, that is one grid, which stands between the positive
cap's ground tip and the ground row, the other three tips on their nodes.
It applies to this shape only -- a block bringing a positive and a
negative rail in off one connector, one cap a rail, stacked between the
rail rows -- and `lead-straight` and `junction-clear` leave those four
tips alone there and hold the rest. With less than a grid between the
caps' ground tips there is no ground row to draw, and the rows below take
it. No ground symbol stands over a part, so the rule against one is not
narrowed. `split-rails` reads it (`templates.split_rails_block`,
`pinblocks._split_rails_block`; `SCH_SPLIT_RAILS=0` draws it as the rows
above).

**Connector fan.** A connector's pins all leaving on straight horizontal
runs, each dropping vertical at its own column further out, nearest pin
nearest. usb-c J1 and node-board J1. This is the procedure above applied
to a connector instead of a chip.

A template is a block from step 1 with its shape fixed. Recognition is
by topology: what the part's two nets are (pin, rail, ground, another
part) decides which template it is. That is the same test `is_bypass`
already makes for one of them.

## Ugly goes far out



So the procedure's order is not only bottom-up. It is easy first: the
ground bus, the rail buses, every hang and series part that draws
straight, each in the next free slot out. Then whatever cannot draw
straight -- a bridge, anything that needs a U -- takes the slot past
all of them, where its bend touches nothing. A builder that puts the
bridge close to shorten its U, and pushes R4 and the flags out a slot
to make room, has the priority backwards. A flying cap is the exception:
nothing but the chip is on its nets, and it may lie at its pins
(Templates, Flying cap).

Crossings are not the cost: a bus may be crossed, and it is common and
normal for one wire to cross unrelated runs to reach a spot where its
block of components can sit. What is not wanted is a run of wiggles.
On the reference stepper sheet C6's drop crosses the DIAG and UART runs, R1's run crosses
the +3V3 and +24V buses, and every right-side run crosses both rail
buses. None of that is a finding. A wire that bends more than once to
reach its block is.

## Ground is its own rule



So a chip's ground pins do not each hang a symbol, and they are never
labels ("labels are not right here, or for ground ever"). One vertical
line stands in the first column past the pins, clear of them, down to
one ground symbol, and each ground pin runs straight over and joins it.
The hand-cleaned motor-blocks sheets label
their ground pins; those were massaged, not canonicalized
them, so they are the reference for arrangement and not for ground.

A cap's ground gets its own symbol. "Very rare it
would join another ground bus. I tend to only like vertical busses
coming off of connectors or ICs, anyway. A cap has to come out
horizontally to find clear space, then drop down to its own ground."
So a bus is a chip's or a connector's, vertical, and `joins` charging
a cap on a chip's bus is right. Open: whether both sides
of a chip get a bus or the far side's pins cross.

On a side with a ground bus: the
breathing room is one column. "Ground gets the first column, which I do
think should be 2, not 1 or 3." "First column is for the bus (no matter
where the settings put it, so R2 and C2 no longer stand against a
chip's unused pins. And the rail: "It either shares the same column ...
if it can, or it gets the column it is assigned as the count runs
through the bits. One grid and three were readings of "first column",
not stated numbers.

On a side with no bus, nothing is forced out of the first column and no
gap is kept for a bus that is not there: whoever the count gives the
column to takes it. So the first column is not the buses' alone: it
is whoever the count gives it to. Ground takes it when the side has a
ground bus; with no ground, a rail; with no bus at all, the first part or
flag. The placer's first column on a bare side (`next_k`, `next_col`, a
lying part's `k_s`, an out rail's run, the flag column, a one-wire stub,
`_scoot`'s floor) is `GND_OUT`, and a turned flag on a side the placer
drew with no bus may stand there too (`route._port_candidates`); with a
bus, a turned flag still starts at `FLAG_FIRST`, one past it.
`order-out` fails a bare side whose nearest standing part or own flag
stands past the first column with nothing holding it.

## Looks

Every build ends with a look or it is not finished. A look costs 11-14k
tokens and under thirty seconds; an agent driving the tools spends 120-185k
each on the tools and looked once. `sch build` already prints NOT DONE
for an unlooked tile. The rule is that NOT DONE is not a report -- run
the drafter, record the answer, then report.

## The buck, and a tap on a drawn pin

A buck should look like a step-down converter: its output cap is not a
decoupling cap. Read as bypass caps (rail to ground), C5 and C6 stand in
the decoupling row and L1 stands up as a hang to a rail, which is not
that drawing. Read off the XL1509 datasheet's typical application
(fig. 4):

**Output filter.** A rail the block makes -- `flag +5V out` on a power
net -- is not bussed and its caps are not decoupling. Off the switch
pin: the catch diode (a hang to ground on that pin) stands down from
the run at the first column to the ground baseline; the inductor lies
on the run past it; the node at its far end runs on as the rail row;
the rail's caps stand down from that row at the decoupling pitch,
measured from the node, to the same baseline (further apart when a
cap's text would come within a grid of the next one's body: a 270 uF
polymer cap beside its 47 nF); the rail symbol stands
up over the last cap (the bypass shape, a cap under its rail's
symbol). A chip pin on that rail (feedback) runs one grid out, over
the top of the chip four grids above the top pin row, and down to the
first cap's column on the row: that is the output
node, and nothing joins on the inductor's pin tip (`clear` says so).
With one output cap the first cap's column is the rail symbol's, and
the return would run down through the symbol: it lands on the row on a
column of its own instead, two grids short of the cap's (a junction two
grids from the next, `junction-clear`), and the symbol keeps its place
over the last cap with no wire touching it (lm2596-typical,
xl1509-typical, lm3670-fixed). The return comes over the chip clear of
everything standing there: it rises a grid over every part, symbol and
other net's run between its two legs -- an end pin's caps and their tee,
the hangs' rail symbols (tps62130-out-2v5's VOS over C1, C7 and R3's and
R1's VOUT symbols) -- and its riser steps a grid out where the chip's
own label reaches the first grid, the inductor standing a grid further
out for it (lm3670-fixed). Over the top, not under the chip or along
its own row: that is the house drawing (`SCH_RETURN_CLEAR=0` draws the
old return).
A `rail NET on REF.PIN` line in the circuit file on that chip pin
(`rail +3V3 on U1.1`) draws the pin on the rail's symbol instead: the
pin's row runs a grid out and turns up a grid into a symbol of the pin's
own, and no return goes over the chip. The rail row then carries the
filter alone: it ends at the caps, nothing lands on the first cap's
column, a lone cap's column is the node with no column two grids short
of it, and the rail's symbol stays over the last cap. The symbol is drawn
with the pin's own side and holds that side's first column: no rail bus
takes or shares it, a bus whose line or symbol would come within a grid
of the symbol and its name stands out past it, and the side's columns
stand clear of it the same way (a bypass column that would take the
first column stands out past the name). A side pin with no pin of its
side on the row a grid over its own takes the form (the side's top pin,
or one two rows under the next); on any other pin, and on a top or
bottom pin, the line draws nothing, the return goes over the chip, and
the build says so.
That symbol makes no height for `rail-height` (the rail is not bussed) and
holds the first column for `order-out`; `output-filter` reads the row the
same in both forms (`pinblocks._wears_rail`, `templates.rails_said`).
The rail's own parts stand on the row whether or not a chip pin carries
the rail: an output fed back through a divider has no pin on it, and its
caps are the filter's (`T.filter_rail_parts`). A resistor in series with
its cap from the rail to ground (the output cap with its ESR drawn) is one
column off the row, standing like a cap (`T.filter_columns`). A post
filter -- an inductor or bead from the rail on to a second rail the block
makes, which no chip pin carries -- lies on the row past the caps, the
rail's symbol two grids past the last cap where the row goes on, the far
rail's caps standing down past it at the same pitch under its own symbol
(`T.post_filter`; mc33063-step-down's VOUT -> L2 -> VOUTF). A flyback's
rectifier off the transformer's winding is the part that carries the rail,
and the secondary's caps stand down off its cathode. An external switch on
the controller's switch node -- a transistor with a pin on that node and
its gate on a pin of the same side and nothing else -- stands over the
run past the chip's own parts, its pin on the node a grid over the row and
dropping to it, its gate one wire from the chip's gate pin (stepping up
once where the rows do not line up), its third pin up into its rail
symbol or its net's flag; the inductor lies past it and its text
(`T.external_switch`; ltc1624-step-down-3v3-2a's Q1). Where the switch
node has no chip pin (the FET is the switch: tl5001's P-FET, lm3478's
low-side boost FET) the filter hangs off the transistor's end pin, which
is not drawn this way yet.
`pinblocks.output_filter`; `check.rail_faces` leaves such a part
alone. The same sweep found a junction on a
gate pin's tip in powerin (Q1.4) and solenoid (Q1.1): two parts on one
pin each ran from the tip and met there. Now a pin's parts chain along
its run -- each later one starts where the earlier one's column meets
the run, further out, never back at the tip (`pinblocks.run_start`;
the procedure's "next free slot further out", applied within one
pin). Both rebuild clean;

**Turning a chip over.** The filed XL1509 symbol has OUTPUT on its
left, and a step-down reads left to right. `face U1.2 right` in the
circuit file turns the chip over (Placement.hflip) so that pin leaves
that way; the sides follow the placed pins.

**Tap.** His stepper sheet lacked the UART_PDN label at pin 14. `sch
edit DESIGN "tap U1.14 1.5 -2 stand"` puts a flag on a stub off the
pin's drawn run, DX out and DY rows off, the box standing down the
stub -- the only clear spot there, between the ground bus at three
out and the chip. The default (3, -2) with the box lying flat is the
shape the placer draws for a tapped pin. A block tile's window now
covers its wires, not only its parts and ports; the feedback run left
the top edge before.

## a flag for an anchor

The keys fixture had failed since pin-blocks became the default placer
(d876802, bisected), on two blocks whose parts have no chip pin on
their net inside the block.

**A chain through a switch.** BOOT is SW1 and R4 alone: +3V3, SW1, the
BOOT0 node leaving for U1, R4, ground. `_chain_block` stood it, but a tact
switch's pins leave its side, so its tips sat a body off the column; the
wire to R4 slanted, was dropped, and BOOT0 split. `_column` slides such a
part onto the column the way `stack` already did beside a chip, parts it
from its neighbours by two grids, and taps a flagged node with a box lying
on a run off the column, away from the bodies. The switch's rail pin takes
`stack`'s one-grid dogleg to its symbol.

**A hang whose pin is a flag.** D1 and D2 run from each connector's 5 V up
to +5V. U2 has no pin on V5_USB or V5_LINK, so the survey reads them as
hang-to-rail from no pin, and they went to the spare row. `_flag_hangs`
stands them in a row under the block the way examples/pin-shapes/hang-to-rail.txt
stands R1 on EN, the flag lying on a run into the foot where a chip pin's
run would come in.

## The op amp's feedback row

An op amp with feedback is drawn as two stacks of horizontal rows above
the unit, meeting at two vertical spines. Everything is derived from
connectivity; nothing keys on the part being an op amp.

S is the net on the inverting input and O the net on the output. F is
the two-pin parts spanning S to O, resistive first. I is the parts
feeding S from anywhere else -- a summer's inputs. n = max(|F|,|I|).

The stacks are top-aligned. F[j] takes row n-|F|+j and I[k] takes row
n-|I|+k, so the top of the feedback stack and the top of the input stack
share the top row. The output leaves on that row, and so does an input
that arrives as a bare flag rather than through a part. A lone feedback
part against three inputs sits on the third row beside the highest
input; one input against a four-part feedback stack rises to meet its
top. When the stacks are equal height this is the same as counting from
the part.

The shared top row is enforced as an outcome, not trusted to an order.
A feedback part stands over the unit, where the unit's own rail pin
points up into the rows; an input stands off to one side where nothing
does. So the two stacks meet different obstacles, and no placing order
guarantees their tops line up -- on expo-rail R14 climbed a grid past
U1A's VCC symbol while R8 kept the row below. `_feedback_rows` checks the tops
(`_misaligned_tops`) and, if they came apart, places again with that slot
floored at the higher of the two.

Each side has one spine, running from its pin to the top row. The inputs
reach right to the summing spine and the feedback reaches from it to the
output spine. `reserve_summing_buses` reserves both, with a tooth on
every network row running from the spine out to that row's furthest pin
of the net -- to the spine, not merely between pins, since an output row
usually holds a single pin. The reservation alone does not win: the
spine lost to a cap's own short drop by the cost of one turn. What makes
the spine draw is route order -- the pin on the spine's far row is wired
first, so its wire runs the spine end to end and the rest tee onto it
(`layout.sum_bus`). Off-grid loop cells of the net inside the spine's
span are dropped, or a half-grid column beats the spine.

The router starts a net from a seed, the net's first pin in file order.
When that pin is a stranger to the unit's network -- a far pin on the
same net -- the spine's foot joins it as a second seed. Otherwise the
network's own parts reach for the stranger, fail, and hang their label on
the spine: svf-bjt's C4 put INT1's label at the top of its own spine and
the op amp's wire went half a grid over to pass it. The stranger stays a
seed so it never routes itself; making the foot the only seed sent
expo-rail's R2 thirty-four grids across the sheet to reach Q1A. The
spine records its foot and its network's pins for the router
(`sum_foot`, `sum_members`).

The spines are read off the sheet, not the placer's memory:
`unit_networks` finds every unit with a feedback network from geometry
and connectivity, the same way `unit_loops` finds a follower's loop, and
`edit.reclaim` lays them again. Kept in the placer's own bookkeeping they
were lost whenever a layout was rebuilt from its placements -- a block
composed into its sheet, and every `sch edit` -- so only a plain fresh
build drew them.

A flagged terminal of either spine is pinned at the spine's head on the
top row (`pin_network_terminals`), not beside the pin. So is any label a
spined net needs to reach the rest of the sheet: `_cluster_port` tries
the spine's head, pointing out, before it walks out along a pin. Out
along the op amp's own pin, expo-rail's VB1 left U1B at pin level; where
the head is taken -- a top-row input stands there -- it falls back.

Rows start two grids apart and climb. A label may not stand in a run
another part has already reserved, or the wire in that run dives under
it; `served_pins` lets a body stand on a lane of its own net, which is
right for the body and wrong for its label, so `_text_clear_of_loops`
checks labels alone. When a row is taken the part climbs rather than
sliding sideways -- column outside, row inside, for both stacks -- and
the first input fixes the column the rest hold. The taller stack is
placed first and sets the rows; the shorter one top-aligns onto it.

A follower's output ends in a downward rail symbol and has no onward
row, so the feedback loops over the top and encloses whatever hangs off
the unit's top, the rail symbol included. The rail claims its room
first: `_rail_room` holds the stub and the symbol's own rect for a rail
pin pointing the way the loop goes, bounded -- a pin's lane runs out
without end and cannot be the thing the loop avoids. A reserved loop is
exempt from `MAX_LEN`; once it climbs to clear the rail it is long, and
over budget both its pins were ported as two facing labels. A rail pin's
lane is as deep as the glyph it draws (`_lane_len`), not a box sized by
the net's name, which put thirteen cells in front of a ground pin.

`unit_pair` is the geometry test: two pins of one unit exiting sideways
on opposite sides, one alone on its side. A BJT with collector-base
feedback fails it because the collector exits upward. A Howland's second
network, feedback to the + input, draws symmetric about the part without
anything knowing it is there, because each network's side comes from
which half of the unit its input pin sits in. Its two networks share an
output, and the one above the unit owns that output's head, so OUT
leaves on the top row and not the bottom one.

`kicad_out._orientations` keys its symbol fold on the unit. Folded on
part number alone it turned one unit of a split part into another at 90
degrees, so op amps drew with their inputs facing down and `unit_pair`
failed.

In `sch/pinblocks.py`: `_feedback_rows`, and the functions below it
(`unit_network`, `summer_input`, `_place_feedback`, `reserve_summing_buses`,
`pin_network_terminals`, `reserve_unit_loops`, `unit_networks`,
`_misaligned_tops`). In `sch/route.py`: the seed and route order on
`sum_bus`, `_wire_at`, `_on_reserved_loop`.

Pin blocks draws the rows, and the orbit placer is gone.
`_place_one` lays a unit's networks first, then the side procedure draws
the unit's other pins -- its rail pins, its + input's reference or
divider -- round them. The spine pins and a follower's two pins leave the
side's flags: the spines and the loop are their wires, and their flags
stand at the heads or three grids out. In a block of several anchors a
network's parts are its unit's, whatever other anchor shares the nets,
and a satellite run off a follower's output keeps the loop. The
decoupling row stands `FB_DECOUPLE` over the top row. The five shapes the
rule has to cover are in `docs/opamp`: follower, two-input summer,
transimpedance, three-input summer, Howland. Build with `--fresh`;
without it the kept layout.json is redrawn and a placer change shows
nothing.

**Pots across the summing node.** A pot can be both F and I: its wiper
on S, directly or through one series part, one end reaching the block's
input node X through a chain of two-pin parts and the other reaching O
through another (an active Baxandall: the bass pot with R13 and R14 at
its ends, its wiper through R15; the treble pot with R16 and C7 before
it, C8 and R24 after). Two or more such pots, the other input on a quiet
net, are drawn one row a pot over a summing row, the amplifier hanging
under it as an inverting stage does. Each row runs from X's spine on the
left (the input's lead lying on the top row from its flag, X's flag there
when it has no lead) through its input chain, the pot lying wiper down,
and its feedback chain to O's spine on the right, O's flag at the spine's
head on the top row. The wiper drops onto the summing row, through its
series part standing in the drop when it has one; a part across half the
pot (C5 and C6, each from an end to the wiper) lies on a row between the
pot and that part, from a drop off its end's node to the wiper's node,
its labels over it. The rows whose wipers go through a part stand
nearest the summing row; each row's pot stands right of the pots under
it, so a drop crosses only wire, and the feedback chains start together
past the last pot. The inverting input rises on the first column, in line
with the other input's drop to its quiet net, straight up into the drop
of the first pot whose wiper is on S itself: one wire with one bend, the
summing row teeing off it to the other drops. The rest of the block (the
supply unit and its caps) is the amplifier's own drawing, stood under it
out of the rows' way. Read as F and I it had neither, and the pots stood
as anchors with their caps and the input resistor in the spare row
(strip-ota-3v3's TONE). `templates.pot_summer`, `pinblocks._pot_summer_block`;
`SCH_POT_SUMMER=0` leaves it to the side procedure.

A multiple-feedback stage has a node of its own past the input part: the
input resistor lies into it, its cap hangs to ground from it, the second
resistor lies on into the inverting input, and a part runs from it back to
the output. `_continue_input_rows` draws that node on the input part's row:
a riser a grid out from the input part's far tip to the part back to the
output, which lies as the network's outermost row (`_mfb_row`), the node's
hangs a column each past the riser with their text turned away from it, and
the part lying on past them to its flag. Under the unit that row runs under
the node's grounds, three grids past the lowest, and the anchor's ground
line comes down to those grounds, so a rail-tied other input's symbol
stands on the same line, over the row. On a box's side a hang reached
through a series part stands the same way off a node that also carries a
flag, a part off another row or a bridge (`lay_series`); a divider on the
node, one leg up to its rail and one down to ground, stands in that one
column with the part lying on past it to its flag; and a `draw` line
that names a pin a part does not touch reaches it through the parts the
nets put between them.

## Signal path: sections in a row (signal-loops branch)

A block of several amplifier sections is drawn as its signal path, not as
one island per section. Everything is read off the netlist and the
symbols; nothing keys on a part number.

- A section is a unit drawn as an amplifier: one pin alone on one side
  (the output), two or more on the opposite side (the inputs)
  (`templates.amp_shape`). An op amp, an OTA, a comparator; not a
  transistor.
- A link is one section's output on another's input, directly or through
  one series part lying on that input's row. The path starts at the section
  an `in` terminal reaches, follows links to sections not yet on it, and
  takes one way on at a fan-out. A link back to a section already on the
  path is feedback (`templates.signal_path`). A series part on the input's
  node whose far net only hangs to a rail (an RC to ground off a hold
  node) is a load, not a second way in, and leaves the row to the link
  (`SCH_LINK_PAST_HANG=0` off). A section an `in` terminal reaches whose
  own output leads nowhere (a two-input amplifier's last stage) stays open
  for a path from another section an `in` terminal reaches, which ends in
  it (`SCH_EMPTY_START=0` off).
- Each section on the path stands right of the one before it, its entry on
  the row of that one's output, and the link is one wire with no flag.
  The output keeps a tap only when the net is the block's terminal or
  reaches a part drawn with neither section (`_place_many`).
- A series part between an output and an input is the input's
  (`templates._near_far`): an output fans out by wire.
- An input stack: a second series part into a pin's node lies in the first
  one's column on a row of its own, away from the chip's middle, and tees
  onto the pin's run (`_side.stack_series`). Before, it went to the spare
  row. A channel's feedback across the chip stands away from the other
  channel's row instead, so the two mirror (Templates, Feedback across the
  chip). Returns (parts from some output into an input that carries two or
  more) all stack and the row carries none of them; on an output whose row
  is the path's wire, every series part stacks.
- A part in parallel with the one on an amplifier output's row (both
  from the output to one far net: a rheostat bypassed by a cap) stacks the
  same way, its far node joined to the first one's: a loop, not a second
  part end to end on the row with the output's run through the first one's
  body. The far node is a column a grid past both far tips, as the near
  node tees a grid before them, and a flag on it leaves off that column,
  never off a part's tip (`SCH_PARALLEL_FAR=0` leaves it to the router).
  `SCH_PARALLEL=0` turns it off; other pins keep the old row. The
  loop is the drawing on any pin: a speed-up cap over a chip input's
  series resistor (an optocoupler's LED drive) stacked by hand off the
  row is the same loop, and `sch grade`'s template check holds only the
  part on the row to the pin's axis.
- A closing column: when what lies off one pin's row (a chain on the row,
  parts stacked beside it) all ends on another flagged pin of the same
  side (a snubber and a varistor across a relay's two output pins), the
  row's last far tip leads a full grid out to a column on the grid, each
  stacked part's far end runs out to that column and along it, and the
  column meets the other pin's row, a junction where the row's lead comes
  in. That pin's flag is tapped off its run in the first column, the run
  going on to the column. One straight line carries the net: no riser at
  the tip with the stacked ends hooking back to it (`_side.close_column`).
  Where no straight column reaches, the router joins them as before.
  `SCH_CLOSE_COL=0` turns it off.

Returns are wires. A return is a chain of series parts from an input of a
section on the path back to the output of that section or a later one,
with whatever hangs from the nets between its parts
(`templates.return_chains`). Its parts leave their sections' drawings and
are laid once the row stands (`_plan_returns`, `_draw_returns`):

- The side: a return into an input below its unit's middle (the + input
  as drawn) runs in a lane under the row, one into an input above it over
  the row. `lane REF over|under` in the circuit file overrides it, unless
  its tee would stand in the column of another input's return.
- The lanes: on each side the return from the nearest source takes the
  nearest lane, so returns into one input nest and never cross. The first
  lane stands `LANE_FIRST` past the row's drawings (further when the
  chain's own hangs reach back toward the row), the rest `LANE_PITCH` apart.
- The tee: one grid out from the input pin's tip, between the pin and the
  first column, straight to the lane; a second return into the same input
  tees on from the first one's corner. On the first column itself, two
  grids out, where the unit's other input drops to a quiet net's symbol
  the other way: the tee and that drop are one vertical line (Every
  block).
- The chain lies along the lane from the tee toward its source, each part
  facing the way the signal travels (its input end at the tee). A node
  between two parts carries its terminal's flag on a stub away from the row
  and each hang in a column of its own, on its own rail symbol: the hang
  pitch apart, or more where one hang's text would come within a grid of
  the next one's body (two clamp diodes with their part numbers,
  svf-lm13700-3v3's D1 and D2; `_chain_items`, `SCH_LANE_HANG_TEXT=0`).
- The riser: from the last part along the lane to the gap past the source's
  drawing, then to the source's output row. The next section on the path
  stands past the risers. So does the source's own flag, when its row ends
  in one: the row runs on to the riser's foot and the flag stands two grids
  of its own lead past it (`symbol-lead`; the buffer's VO in
  lm13700-vc-low-pass, LOWPASS in lm13700-state-variable). Left at the end
  of the section's drawing, the riser came down past the flag and back along
  the row onto the flag's point (`_draw_returns`' `past_flag`;
  `SCH_FLAG_PAST_RISER=0`).
- A flag is left only on a net that leaves the sheet (a `flag` line) or
  fans out as a control to several sections.

`sch rules`: row-is-node, order-out and series-then-flag read a part lying
off its pin's row as a stack or a lane when one column of its net runs from
its row to the pin's row (`pinrules.teed`), more than a grid away.

A transistor stage whose two end pins both hang to a rail through a resistor
(a common-source JFET, drain to the supply, source to ground) has for its
output the end that feeds an amplifier's input, on its pin or through one
two-pin part (`templates._feeds_an_input`; `SCH_STAGE_OUT=0` turns it off),
and a path may start at a transistor the block's `in` terminal comes into
when its output drives an amplifier (`SCH_STAGE_LEAD=0`): the stage stands
left of the op amp, the coupling net one wire.

A pair whose tails join through a resistor each (a JFET pair's sources
into TAIL through their degeneration resistors, `templates.tail_through`)
is a pair: each resistor stands straight on under its half's tail pin, the
tail is one wire across their far ends, two grids past them and past
whatever the halves stand between them, and each part on the tail hangs
off that wire between the halves in a column of its own, centred, their
symbols on one row (`_draw_tail_through`; `SCH_PAIR_RES=0` turns it off).
A half on the path keeps its partner beside it, and the next section
stands past the two (`SCH_PAIR_MID=0`); where the two outputs feed that
section's two inputs, each output's tap stands on the row of the input it
feeds, the one into the input nearer the pins a grid out and the other as
far again as the inputs stand apart, so the far half's line crosses its
partner's column clear of that one's tap and both run straight into the
amplifier, no flag (`_pair_in`, `SCH_PAIR_IN=0`).

A return through one part from an amplifier's output into a transistor's
other end pin, both sections of one path (a composite amplifier's feedback
into the JFET's source), is drawn with the transistor; its far end carries
no flag, and the router joins it to the output's wires along its row and
up the output's column (`_return_into_end`; `SCH_RETURN_END=0` leaves the
flag pair).

Not yet: a return with no part on it (an output wired straight back to an
earlier input) is still a flag pair; a chain that forks stays as it was; unused sections and
supplies are shelved as before, not boxed under the path. A chip whose pins
stand half a grid off the grid (the LM13700's inputs) still jogs its row
half a grid, and row-is-node and one-bend say so.

## Amplifier sections: what is drawn

- The returns must be wires (above).
- Yes: the TLV9002 is split into A, B and a supply unit, as the LM13700
  has U1E. Supply pins come off the signal section. (The part's symbol is
  filed in the parts library; the library blocks on this branch name the
  supply unit `UnC`.)
- No: the op amp's output flag does not move to the output line. "I like
  the op amps hanging below lines of components." The feedback rows above
  the op amp, with the flag at the head, stay as they are.
- Yes: a lone reference pin on an amplifier section takes a two-grid stub
  to its own symbol, not a tail down to the baseline (`_side`, `lone_ref`).
- Yes: the library blocks carry a `bypass` line for each decoupler, so each
  stands across the supply pins it serves. `sch rules` own-symbol reads a
  cap declared on a chip's end pin as sharing that pin's rail symbol (the
  end-pin-column's shape).
- Kept as they are: the voltage rating shown on caps; a crossing is free
  (but in the input stack the riser comes in on the side that crosses
  nothing); each part its own reference symbol; ABC as a flag at each OTA;
  signal flags as boxes.
- The LM13700's symbol stands on the grid: its inputs four grids apart
  about the output, every pin tip on the 2.54 grid, so a part on the grid
  lies on its pin's row.

## a wire beside a part

The filter's R3 stood a grid from the riser that brings R4 and R5 back to
the OTA's + input, the riser through its VREF text.
No rule measured a wire against
a part it does not end on: `no-overlap` reads parts against parts,
`symbol-clear` symbols against parts, and the placer's own riser-room step
gave up when the hang's value text stood where it wanted the riser.

The rule (`wire-clear`, `pinspace.WIRE_BESIDE` = 2): a wire running
alongside a two-pin part it does not end on stands two grids or more from
the part's own line, and no wire runs through a text or through a symbol or
flag that is not its own end. The placer: on a side where a return comes
back to an input, the riser holds the first column a grid off the tips and
every hang on that side starts three out, two past the riser; `_scoot`
keeps it there, and `order-out` reads the riser as what holds the first
column. Held, like the other signal-path rules, on a tile that carries a signal
path.

## the checks that were only printed, and the new ones

Three findings the build printed and nothing failed on are rules of `sch
rules` now: a junction on a pin's tip (`junction-clear`), a part on a part
(`no-overlap`), a symbol or flag on a part (`symbol-clear`). With them:
junctions a grid from any pin end and two grids from the next on its line,
and no wire segment shorter than a grid or doubling back (`whole-segments`).
Held to every library block as built (main's blocks and parts),
38 of 91 fail at least one of the four, 30 of them clean on every older
rule: junction-clear 26, whole-segments 20, symbol-clear 3, no-overlap 2.
So the four are held only on a tile that carries a signal path
(`pinrules.PATH_ONLY`; `SCH_RULES_ALL=1` holds them everywhere) until the
other drawings are brought to them. Four of the six came off the gate on
The last two are still on it (below).

On a tile with a signal path `path-wire` is held too: a net whose pins are
all on the sheet and which links the path's sections or returns along it
carries no flag.

## the line is the row of components

 And: "I like the op amps hanging below lines
of components."

The first cut of the path ran the forward wire through the op amp's pins
and left the feedback part up on a riser. By the feedback rows above, the
forward line is the top row: the link from the section before arrives on
the feedback part's row, runs through the summing spine's head, the
feedback part and the output spine's head, and goes on in line into the
next section's series part; the op amp hangs below with its inverting pin
rising on the summing spine and its output on the output spine
(`_plan_returns.line_pt`: the path's line meets a spined pin at its
spine's head). The driving section stands with its output on that row.
The output's flag stands on a stub straight off the line, two grids past
the head. A return on the amplifier's side of the line comes up the
output spine's own column to its foot; one on the other side tees off the
line in the gap (`_draw_returns`). `path-wire` holds the line: the wire
into an op amp's summing node lies along its feedback row.

Sections on one baseline gave way to this:
on the SVF the second stage stands two grids under the first, because the
OTA's inverting input is two grids over its output and the line into it
is straight. `SCH_BASELINE=1` draws the stepped link and the level stages.

## Last: housekeeping, part-less returns, flag shapes

- A return with no part on it (an output wired straight back to an input
  on the path) is a wire like any other return: tee, lane, riser, one
  wire; a second input of the net tees onto its lane. A follower's loop
  (round one unit into the upper of its inputs) stays its unit's.
- A follower's loop comes back onto its output's row on the first hang's
  own column, the other way from the hang: one tee, where the loop, the
  row and the hang meet, the flag running on past it
  (`reserve_unit_loops`, the router's first try `loop_land`). A hang that
  goes the loop's way (a loop under, its hang down) stands two grids past
  the loop's riser instead (`_loop_way`). Two dots a grid apart on the
  output's row are neither: `junction-clear` holds a follower's tile to
  it, path or no path (`SCH_LOOP_ON_HANG=0`, `SCH_LOOP_JUNCTIONS=0` off).
- A follower that makes its rail (its output and one of its inputs on
  the same `power` or `reference` net: the buffer behind VREF) shows the
  loop as a wire and keeps one symbol. The input's own symbol goes; its
  wire leaves a grid out, goes round the unit on that input's side (over
  for the upper input, under for the lower, so no lead of the other input
  is crossed), and lands on the first corner of the output's run. The
  rail's symbol stands at the end of that run, three grids on and a grid
  off the row. The unit that carries its supply pins (a single op amp,
  the section of a quad the package's supply stands on) is the same
  amplifier: the loop's row stands half a grid or more clear of the rail
  symbol on that side, name and all, and the unit's own labels on a riser
  go under the body. A way anything else stands on is left as it was, a
  symbol a pin (`templates.follower_out`, `_follower_loop`,
  `_follower_way`; `SCH_FOLLOWER_SUPPLY=0`, `SCH_FOLLOWER_WAY=0` off).
- The supply units and the sections with no signal of their own stand in
  one row under the path's lanes, level with its left edge, supply units
  first (`_place_many`, housekeeping), three grids apart. On a tile drawing
  its caps apart the row stands three grids under the lowest anchor, the
  caps' row run on past it; with no path to set it against, the cells are
  the anchors no signal leaves, laid the same way from the tile's left edge
  (`_house_under`; `SCH_HOUSE_SNUG=0` leaves them as the shelves dealt them).
- **How far apart two figures of one block stand.** Two sections that
  nothing passes between (two channels of a dual, a unit and the row
  under it) stand six grids apart by their claimed cells (five to seven
  as `sch rules` measures a part, pins and text with their margins), the
  margin between any two figures the shelves set out; the housekeeping row stands three grids under
  the lowest of them, and its cells three grids apart by their claimed
  cells, about two from pin tip to pin tip where both carry unused
  pins. That is the house's spacing and the signed blocks hold it.
- **`room REF SIDE N` sets one gap.** The empty strip between REF and
  what stands next to it on that side becomes N grids, and everything
  past it moves, whole: a run across the strip stretches or shortens
  with it. A chip is measured from its figure (the unit with every part,
  run and symbol wired to it), so `room U1A down 3` brings the next
  section up to three grids under U1A's, and `room U1B down 6` sets the
  housekeeping row's gap under the last channel. A passive is measured
  from itself and its own symbols (`room C3 right 2`: the column past
  C3's text two grids clear; `room C4 right 4`: the cell past the caps'
  row). The strip is looked for in REF's own row (or column, up and
  down) first, so a housekeeping cell's line moves only that row. Between
  two figures the line closes as well as opens; inside one figure (a
  part with parts wired to it on that side) it only opens, since the
  placer's spacing there is a lane or a text's clearance. The gap comes
  out at least N grids and under N + 1, the move being whole grids. Where no empty
  strip stands past REF the build says so (`draw: room ...`) and nothing
  moves. `SCH_ROOM=0` reads no line.
- A lone reference pin on any unit of
  a split part takes the two-grid stub. Over a body the reference stands
  over the value (`scene.marking_positions`).
- A flag's shape follows the signal at its end (`templates.flag_shape`):
  output on the pin that drives the net, input on any other pin of it
  when the driver carries a flag of the net too (a pair's receiving end);
  a net whose flags are all off the driver (a pull-up's end flagged, the
  output wired) and a net with no driver on the sheet take the `flag`
  line's direction; else a box. A pin filed as an input never drives,
  whatever its box looks like (a supervisor's lone EN reads as no output).
  It is decided in that one function as the sheet is written; `sch rules`
  reads layout.json, which carries no shape, so there is no check of it.
- A lane's off-sheet flag stands straight off the lane; the over lane
  stands as near the row as the chain's hangs allow; a return's tee stands
  two grids past a hang in the first column. A feedback row's drop into an
  input is a riser too: a hang off the other input stands two grids past it
  (`SCH_FB_RISER=0` off).

## a branch off the path

A unit that is not on the path, taps the net of one of the path's outputs
with one pin on its left and has no other pin on a net the path's sections
are on, drives nothing back: it is a branch (`templates.branches`; the
VCO's Darlington buffers on TRI and SQ). It stands off the line, wired
from a tee, not behind a flag pair. Off the last section's output it
stands on in line past that section and its risers, its input on the
output's row. Off an output the path goes on from, its tee is one more
riser in the gap past that section, and the branch stands over the row,
past the over lanes, two grids right of the tee (`_plan_returns`,
`_draw_returns`). The net keeps a flag only when it is a block terminal.
`path-wire` holds it: a branch's net with every pin on the sheet carries
no flag.

## a rail made on the sheet, and a transistor hung to a rail

A reference net (a `reference` line: a power symbol's name) that is also
the mid node between one two-pin part up to a supply and one or more
down to ground is a rail the sheet makes (`templates.made_rails`; the
VCA's VRA: R6 from VCC, R7 and C2 to ground). Read part by part it was
three templates and three islands, a symbol on every pin end. On a tile
with a signal path it stands as one column in the housekeeping row, after
the supply units and the unused sections: the supply's symbol, the part
up to it, the node, the first part to ground under the node and the rest
beside it at the hang pitch, each on its own ground symbol, and the
rail's one symbol on a two-grid stub off the node, up (or down) a riser
of its own two grids from the stub's end (`_draw_made_rails`).
Every other pin of the net keeps its own symbol as before. `made-rail`
holds the column; `own-symbol` lets the node's pins share its symbol.

A three-pin part with one side pin and a pin at each end (a transistor)
whose bottom pin hangs to a supply and whose top pin does not is stood on
its head (`_place_one`): the hang rises straight off the pin to its
symbol. A PNP drawn emitter down sent its emitter resistor under it and
back up in a U. `rail-end-up` holds it. A `face` line on one of its end
pins says which way up it stands, over this reading, whether or not its
gate's net leaves its own drawing (`SCH_FACE_TURN=0` turns it off).
A tab pin repeating a terminal (BCP53's collector on pins 2 and 4) is
that terminal again: the part is still three-terminal (`SCH_FACE_TAB=0`
counts pins).

## the path through a transistor, and several paths

A transistor is a section beside the amplifier's shape
(`templates.transistor_shape`, `section_shape`): a three-pin part with one
pin on its left and one at each end; the left pin is its input, and its
output is the end pin that is not on a rail and, of two such, the one that
does not hang to a rail (a follower's emitter, a current source's
collector). A path starts at an amplifier: a transistor joins one only
where a link enters its base, and a row of transistors alone, or a
transistor whose base is a control (svf-bjt's tuning pair, which pass the
signal collector to emitter), is drawn as before.

The line leaves a transistor's output where its own drawing stood the
flag, on the stub off the pin's column: that flag becomes the wire into
the next section (`_draw_returns.flag_to_wire`). A transistor's other end
pin (the emitter, when the collector is the output) is a return's source
too: the servo's feedback comes back from there in its lane, teed off the
pin's column two grids from the tip.

A block may carry several paths (`templates.signal_paths`; the VCA's
signal row and its bias servo). Each is its own row, in the order their
first sections appear in the circuit file, level at the left, each row
under the lanes of the one above, the housekeeping row under the last
(`_place_many`).

Where a one-wire net and a path both claim a part, the path draws it:
the tie is let go when its series part is a link of a path, or its two
anchors are sections of one path (the VCA's Q1-R3-U2A, which stood Q1 left
of the op amp that drives it). Every other one-wire net is as it was.

A branch over or under the row takes the side that leaves the shorter tee,
just clear of what stands there. `path-wire` holds all of it: no flag on a
link into a base or on a return from an emitter.

## where the signal enters an amplifier

On the drafter asking for expo-2t's feedback resistor as a
loop over its op amp: the row is right for an inverting stage, where the
signal current runs in through the input part and on through the feedback
part and the amplifier only holds the node; it is wrong for a stage whose
signal enters the other input and goes through the amplifier. No line in
the circuit file says which: `templates.amp_entry` reads it off the
netlist, from the feedback (the two-pin parts, or the bare tie, from an
input to the output) and from which inputs sit on a quiet net
(`templates.quiet_net`: a rail, ground, a reference, a node nothing
reaches but two-pin parts to quiet nets, a follower's output when what it
follows is quiet).

| the netlist | `amp_entry` | drawn |
|---|---|---|
| inputs and feedback meet at one input, the other quiet | `row` | feedback on the row, the unit below |
| that input carries only feedback and hangs, the other is fed | `through` | the row through the unit, the divider over it |
| the output tied to an input | `follower` | the row through the unit, the loop over it |
| both inputs fed, or feedback to both | `both` | the side with the feedback keeps the row |
| no feedback of its own | `open` | as its pins say |

Which input is the inverting one never enters: a Schmitt stage with its
signal on the input the feedback does not reach is `through` like any
other. Of the library's sections, 17 are `row`, 11 `both`, 10
`follower`, 17 `open` and none `through`: nothing sealed moved.

A `through` unit's output keeps its flag on the output's row
(`pin_network_terminals` leaves it), and on a path the line leaves along
that row (`_plan_returns.line_pt`), the next section two grids past the
unit's output spine or a follower's loop. A net's flag stands on an
amplifier's output before its input (`blocks.sub_circuit`): by pin number
alone a follower whose output is pin 7 carried its flag at pin 6. The
checker's `amp-entry` holds the outcome.

## a transistor pair, and the amplifier that servoes one half

expo-single-supply drew as five islands and fifteen flags: its two PNPs
share their emitters, one half's base rests on VREF, and an op amp reads
that half's collector and drives the emitters. No signal path entered
either transistor, so nothing tied them. Three readings of the netlist,
no line in the file:

- `templates.pair_tail`, `pairs`: two transistors whose like end pins
  share a signal net are a pair, and that net is their tail. The tail is
  never a transistor's output, so the signal path reaches the half whose
  base it feeds (`transistor_shape`).
- `templates.servo`: a transistor whose output is on an amplifier's
  input, and whose tail that amplifier's output comes back to, directly or
  through one two-pin part, while its base rests on a quiet net
  (`quiet_net`). The signal enters that transistor at its tail. (Widened
  the same day to the base: below.)
- `pinblocks._stands_on_head`: a transistor stands on its head when its
  bottom pin hangs to a supply or sits on it, or its top pin goes to
  ground; one of a pair stands as the other does.

`_place_many` stands the second of a pair three grids past the first,
tails level, and the servo three grids past its transistor, its input's
row (the head of its feedback row) two grids off the transistor's output
pin. The tail and the servo's two nets lose their flags and the router
draws them (`layout.tie_nets`: the unit's spine foot is no second seed).
A series part on an end pin whose far node is one of those wires ends
bare (`_end_run`). A tie is taken only where the one that moves is on no
signal path and the one it stands by ends its path or is on none.

The router lets a run end on a wired part's tip only from the tip's own
row or column: from off the line it made a T on the tip.

The checker's `pair` and `rail-end-up` hold the outcome.

## a dual on the supply, a servo at the base, and returns from beside the path

expo-rail drew as four islands and twelve flags. Its dual PNP has both
emitters on VCC, so the halves share no signal net and were no pair; its
servo reads Q1A's collector and drives Q1A's base, not a tail; and the
link from the summer through R12 into Q1B's base was dropped because R13
also lies on that base. Four widenings, no new reading and no new rule:

- A pair (`templates.pair_tail`): a supply is a tail too between the two
  halves of one dual. A matched dual is bought to be a pair; two lone
  transistors on one supply are only neighbours, so they stay apart. The
  tail on a supply is two symbols, level, not a wire.
- A servo (`templates.servo`): the amplifier's output comes back to the
  one pin of the transistor that is not resting on a quiet net: the tail
  when the base rests, the base when the tail does. It stands beside its
  half as before; the sensed net is the tie's wire, and the drive is too
  when nothing else is on it.
- A link into a base (`templates.signal_paths`): a second part on a
  transistor's base whose far end is another amplifier's output is that
  amplifier's return, not a rival for the base's one input.
- Returns (`templates.return_chains`, `pinblocks._plan_returns`): what
  stands beside the path's last section, the pair's other half and the
  servo beside it, is further along the path. A return may come back from
  it, in the path's lanes. So VB1 leaves U1B once: R13 lies in a lane
  over the row into Q1B's base, Q1A's base tees down from that same lane
  (a return with no part shares the lane of one with parts from the same
  output, on the same side), and R2 lies in a lane under the row into the
  summer's + input.

Two placements follow from that drawing. A lane over the row stands over
what it passes, not over the tallest drawing elsewhere on the row (the
summer's bypass cap). A return's riser into an input whose column off the
tips is the unit's summing spine on its other input stands a column
further out, and the hang on that pin two past it (`_spine_beside`): two
signal inputs' wires in one column read as one. A riser and the other
input's drop to a quiet net go opposite ways and never overlap, so those
two share a column and read as one vertical line (Every block).

`pair` and `path-wire` hold it.

Later the same day, from the drafter's look at it, three more:

- A bypass cap on the top supply pin of a unit that hangs under its own
  feedback row (a TLV9152 carries its supply pins on unit A) stands
  beside the unit, past its output spine, its ground level with the
  unit's and its own rail symbol over it; the pin keeps its own symbol
  under the row (`pinblocks._bypass_beside`). Wired up the pin's column
  in the shape, the rail ran through the feedback part over the unit
  and the cap stood on the line the output leaves along.
  When the output's row runs on past the spine (the output a flagged
  terminal, or an open drain's pull-up hanging off it), beside stands
  the cap across that row and its wire lands on the output's. Then the
  feedback row stands high enough over the unit, and the one cap tees
  off the pin's own column inside the loop as on any top pin: a grid
  off the column, over the body, its text over the column, the column
  running two grids past the tee to the pin's rail symbol
  (`pinblocks._bypass_room`, tlv7021-inverting-hysteresis's C1 under R3;
  `SCH_BYPASS_INSIDE=0` stands it beside again).
  Turned over, the same: a unit standing over its own feedback rows (an
  op amp whose - input is drawn down) has its bottom supply pin's cap
  beside it past the output spine, wholly under the body, ground down
  and its own rail symbol up (`below=True`); `end-pin-column` reads it
  so (jfe150-noise-test's C4 on U2's V- under R6).
- A top or bottom pin's hang standing back toward the chip clears the
  anchor's own reference and part number by a grid, as it clears every
  other part (`pinblocks._end_shift`): a JFET's source tee up to V- stood
  0.42 off U1A's text (jfe150-noise-test's R3, `text-clear`).
- A tie stands beside the drawing it serves by that drawing's shape, not
  its bounding box (`pinblocks._profile_dx`): three grids past what the
  other holds at each height it holds something. The servo's input row
  ran left of the unit over empty air and held it nine grids off.
- A return off an op amp's output whose head carries no line onward, the
  only return on its side, runs on up (or down) the output spine's own
  column from the head (`_plan_returns`, `c["crown"]`). In the gap past
  the head it ran past C2's node and came back to it. VB1 now leaves U1B
  on one vertical: up to R13's lane over the row, down to R2's under it.
  The two returns stay on opposite sides: R13 and Q1A's base are over the
  row, U1A's + input under it, and each lane is as short as its ends.
  `path-wire` fails a return that runs past its node and back while the
  node's own column is clear.
- A wire coming to an op amp's output node from past its feedback row
  (expo-ss-3v3's R11, the servo's way back to the emitters) lands on the
  output spine's head, over the pin (`route._wire_group`). Let land anywhere
  on the row, it joined between C2 and the head, and the output ran out
  past that junction and turned back to it. `path-wire` fails a join
  short of the head.

## a return rises on the near side of its node

vca-lm13700-3v3: R3 lay high over the row to clear R5 and its VCC symbol,
and its return went round them. It now lies just over U2A and its return
is one straight wire onto Q1's emitter column, R5 lifted to clear it
(`pinblocks._near_riser`, `_lift_hang`, the low lane in `_plan_returns`;
checked under `path-wire`).

## a reference faced up at one pin

expo-2t's Q3 is a PNP whose emitter hangs from VREF through R5. The file
said `reference VREF down` and `face R5.1 up`; a net had one kind, so R5
hung to ground, the PNP stood emitter down under a ground-shaped symbol
and its output left upward. A reference is
neither supply nor ground, so its kind is read at the pin
(`templates.kind_at`): the net's own way, or the way a `face` line faces
that pin. The hang's template, `hangs_to` (so `rail-end-up` turns the
PNP), the symbol's kind (`route.claim_port`, `place.place_ports`,
`place.rail_pin`) and its drawing (an upward triangle, its name past the
point: `scene.port_item`, `kicad_out`) all read it. A port's kind is kept
in the layout, so the way it stands survives a rebuild from placements.

The symbol no longer turns. An upward triangle over R5 beside
downward ones at R13 and the summer read as two nets, so the symbol
stays one way and the wire jogs over and down to it. `kind_at` still
turns the hang and the PNP; the symbol is the net's own kind, pinned two
grids beside the pin's end on the side away from the part's text, and the
placer draws its three-segment wire (`pinblocks._jog_faced_references`;
the router's own hook was half-grid kinks).

## from a drafter's look at the filter

**An amplifier under its feedback row carries its reference under the body.**
The row's part lies over the amplifier with its value, and a capacitor's
rating, under it; the amplifier's reference used to stand over the body, in
the same column, and the three read as one label ("2.2nF / 50V / U2A" for
C1). Where a feedback row stands over a unit the placer sets the unit's
text under the body, reference over value, the way an OTA already reads
("U1A / LM13700"): `text_side 3`, which `scene.marking_positions` now
honours for a part with pins on its sides. It holds for every op amp hung
under a row: the integrator, the summer, the transimpedance amplifier.
Where a row stands under the unit as well (a Howland pump's), the rows
are laid again once the text is under the body, so the lower row's
reference does not read as the text's third line.

**A follower whose labels stand in its loop's way carries them under the
body too.** A unit with pins on all four sides prints its reference and
part number beside its top pin, and the loop comes back down a grid off
the output's tip. A part number's line reaches over that column
('TLV9002IDDFR', five grids): no row round the unit was clear, the loop
was left to the router and the follower came out as a pair of flags
(port-move's U1A: `flag-terminal`, `amp-entry`). Where the unit's own
labels are all that holds the loop off, and the spot under the body right
of the bottom pin is free of parts, symbols and kept wires, they go there
and the loop is reserved (`reserve_unit_loops`, `_labels_under`;
`SCH_LOOP_LABELS_UNDER=0`). Labels that leave the column free stay.
`ref-under-row` holds it.

**A part's text clears the body beside it by a grid.** Two hangs side by
side carry their text on the same side, so the inner one's text stands
between the two bodies (R3's "R3 / 2.2kΩ" between R2 and R3 on the
filter). `fit` already moves a column out until its box, text and all,
stands a grid from what is on the sheet, and `_scoot` stops a grid short
of the same box; the filter's R2 stands five grids from R3 for it, the
text 1.8 grids from R2's body. `text-clear` now holds that grid on a tile
with a signal path: a text less than a grid from the body of another part
at its own height fails. A row's text over the part under it is the rows'
pitch, and is not this rule's.

**Two returns into two inputs of one section never stand in one column.**
Each return tees off its input's row a grid from the pin's tip, the upper
input's going up to its lane and the lower input's going down, so on the
filter R13's return and R4 and R5's stood on one x, a pin pitch apart, and
read as one wire. `_plan_returns` now gives the second its own column, two
grids off the tips: the upper input's return is asked first, and a return
steps out only where its tee still stands `WIRE_BESIDE` from every hang
on its side of the row and its pin's run reaches a grid past the new
column. On the filter that is R13's, going up where nothing hangs; R3
keeps its place two grids from R4 and R5's. Where neither return can
step out the column is shared as before and `wire-clear` fails the tile:
two different input nets of one section, each with a wire standing off
its own pin's row on the same x.

## a bypass cap stands off its own pins

The decoupling row lost which pin a cap serves; layout then guessed.
After a forced draft of stm32g474rbt3-core with every cap
on its pin. The file says which pins (`bypass C1 U1.16`, one cap for
adjacent pins on one rail: `bypass C6 U1.28 U1.29`; a cap per pin is
"an academic exercise and not reality"). On a side:

- Ground takes the first column, one bus for every ground pin.
- Each declared cap takes the next column past the buses, always
  inside the flags; the caps take the bottom-up count by their lowest
  pins among themselves, before the side's other hangs (power
  next to ground). It stands on the
  ground baseline like R1 on BOOT0; the column runs on up past the
  chip to its own rail symbol on the rail row (the rail hangs' row,
  five above the body top). Its pins run straight out to the column.
- A rail pin with no cap keeps its bus, its symbol lifted to the same
  row when the chip has any cap columns: one height for every rail.
- Where a column crosses a row on the same rail there is no dot.

- Columns at a hang's pitch, five. The slot measured a standing cap
  by its filed length and every column came out eight wide.

A `bypass CAP bulk` cap, and a cap with no line, stay in the row
above; the second is reported until the file declares it.

## up, down, out

The bypass-column rule generalizes. A pin's row is its node, and every
part on it goes up to a rail, down to ground, or out. In `_side`
(`pinblocks.py`, the node path; `SCH_NODES=0` draws the older way):

- A column holds at most one part up and one down. A divider's two
  resistors share one ("up and down resistors should be in the same
  column in a divider. the cap then comes further out a column"); the
  down leg of the up leg's kind pairs with it, the rest keep the order
  they were read in. `row-is-node` fails a row with a part up and a part
  down off it each alone in its column (powerin-protected-rail's R6 up to
  VPROT and R1 down to ground off Q1's gate, two columns apart; a tact
  switch's column is its run's, a grid out from its tips;
  `SCH_RULE_UP_DOWN=0` off).
- A lone up part shares a column whose down part hangs off a lower pin:
  the verticals never meet (stepper C4 over C6).
- A part stacked off the row (an input stack, its riser going up) over a
  hang going down off the same row between the pin and the row's first
  part rises from the hang's own tee: one column, one point, the riser
  up and the hang down (battery-soft-power's R1 up to BTN_SENSE and R2
  down to ground off BTN; a riser a grid past the hang's tee read as two
  dots side by side). `SCH_STACK_SHARE=0` tees it a grid before the
  first part as before. Two going the same way keep their own columns.
- One count for the side, bottom pin first; flags furthest out. A
  bypass group is a column like any other.
- A divider reads whole. A pin whose row runs on out through a lying
  series part, and carries a part hanging off it to a quiet net (ground,
  a rail, a reference), is that series part's divider: the hang is the
  other half, and it stands in the column beside the series part, the
  pin's hangs last in the count, so no other pin's hang stands between
  the two ("that is all about communicating that there's a divider. So
  having them split up loses that communication": strip-ota-3v3's R8
  over R9 onto U1B's + input, R10 off the - input nearer the chip; it
  stood between them). Pins of this kind keep the bottom-up count among
  themselves (`divider_pins` in `_side`; `SCH_DIVIDER_BESIDE=0` counts
  them with the rest).
- Columns are as wide as what stands in them. Rail buses sit as close
  as their symbols' names allow; a column starts two grids past the last
  wire and moves out only to clear a part, its text, or a symbol.
- `_scoot` runs once the sheet is whole: each column, then each side's
  flags, slides toward the chip until it would come within a grid of a
  part, text or symbol, or two of another vertical wire. A side whose
  flag nets the router finishes keeps its flags where they stand.

A part lying in series on a pin's row takes its place in the same
count: it lies two grids past what stands inside it, and its far
node's hang stands right past it as the next column (charger: D1 and R2
on CHRG# inside C1 on VCC, the pin above). The one exception is checked
directly, not guessed: a lying part whose box, label included, a row
will run through (a pin still to come, or any flagged pin, its flag
furthest out) lies past everything as before -- "the thing you're
trying to avoid is lines crossing a label". Two series parts on
one row, a fork, a part reached through another, and a flagged pin's
tapped series part stay on the old path.

Not yet on the node path: an output filter, a fork's own shape (its
signed sheet stands), and a pin carrying a bridge (to think about).

Open: flags on consecutive rows refuse each other in one column
(fixture floating_in2, M_ISEN). Where flags stand relative to the
columns: settled below.

## flags after the ground bus,

so a reader sees which pin carries which net without following a run
across the sheet. On a flagged pin with a pull-up or pull-down: "the
pull up or pull down doesn't scoot out, it scoots up or down, and
pushes the whole flag column out by that new required spacing." One
flag column a side, never two. In `_side` (`SCH_FLAGS_IN=0` draws the
flags furthest out, as above):

- Order out from the pins: the ground bus and bare rail buses (they are
  the same kind of vertical wire); then what a flagged row carries -- its
  hang standing up or down at a junction on the row (MCU R10, R14, R15),
  a chain to a rail (ch32 R3 through SW1), or a series part lying on the
  row toward its flag when it is the row's one part and the flag its far
  net's only pin (stepper R3 toward UART, UART_PDN tapping off before
  it); and each declared bypass cap's column ("always inside the flags");
  then the one flag column; then every other column (hangs on unflagged
  rows, series parts with a hang past them). A bypass cap's column is
  inside the flags, not past them, and the placer and `order-out` hold
  it there. A hang on an unflagged row whose column meets no flagged
  row's run may stand inside the flags too, in the first column: an
  optocoupler's LED cathode resistor down to ground under the anode's
  IF flag, the flag ported out past it. The placer still stands it past
  the flags; `order-out` accepts either (`SCH_HANG_IN_FLAGS=0` holds it
  out).
- Power next to ground. The bypass caps'
  columns stand first, right past the buses, bottom-up by their lowest
  pins among themselves; then the flagged rows' hangs in their own
  bottom-up count; then the flags. A side with no flags keeps the same
  order, caps first, in one count. (Until then a cap took its place in
  the one bottom-up count with the hangs: the high-side switch's C2 on VS
  stood between D3 on OUT3 and D2 on OUT2; now C2, D3, D2, the flags.)
  A rail bus can stand out for a lone part sharing its column only while
  nothing stands past the buses; with the caps first, a side with a cap
  column no longer slides its rail. No library block's drawing showed
  that slide on such a side (every block with a `bypass` line
  placed: the one slide, ldo-ldl1117-3v3's C1, is on a side with no
  cap column).
- The inside columns take the bottom-up count among themselves at a
  hang's pitch, up and down kept apart. The flag column stands two grids
  (`FLAG_IN`) past them, or two past the buses when there are none; on a
  side with neither it takes the first column. A flagged row runs on
  from its junction to its box.
- Every column after the flags starts past the widest box on the side
  plus two grids; a bridge stands past that box as it stood past the old
  column. A side with no flags is drawn as before.
- An unflagged row passes between the boxes at its own row; a flag has
  no vertical wire, so nothing is crossed. An inside hang's vertical
  crossing other rows is free.
- `_scoot`: the inside columns toward the buses, then the flag column,
  then the columns past it, then any leftover flags.
- A chain from a pin through series parts to a rail or ground is a hang
  and stands in one column, flagged pin or not (the signed
  series-then-hang sheet; Micro J's R20 and D6 off PC9). A chain whose
  inner node also carries a flag, a clamp or a third pin keeps the old
  path (clamp-to-rail's R3 into IN1_C joined IN1_C to IN2_C).
- A series part whose far node forks one leg up and one down at most lies
  on its pin's row, its legs standing in one column a grid past its far
  tip and the node's flag running on past them (Micro J's SUSTAIN: R12,
  then R13 up and C31 down). Two legs one way keep the
  one-above-two-below sheet, the series part standing.
- A part lying on past another (D2 past D1) leaves the node between them
  its own: a hang reached through the first (softpower's SW1 to ground)
  stands in a column a grid past its far tip and the second lies on from
  that join. Only where the node holds nothing else, no flag; can-port's
  SPLIT and boost's VOLED keep the old path. Two legs to ground there (an
  enable divider past its series resistor on EN: the lower resistor and
  the clamp zener, the upper resistor lying on to the ENABLE flag) stand
  a column each, the second FORK_PITCH further out, the row running on
  through its column to the part past them (`SCH_NODE_TWO_DOWN=0` spares
  them as before).
- That column stands further than a grid past the far tip where the series
  part's own text reaches it on the side a leg stands: half a grid of air
  between the text and the leg's wire. With a signal row of the chip a
  grid or two over the series part (its run would cross labels standing
  over the part) and none as near under, the labels go under the part
  first, where the writer would put them anyway, so the column sees them
  (st25r3911b-minimum-single: L1 on RFO1's row under RFI1's, C11's drop
  through L1's part number until then; `SCH_HANG_PAST_TEXT=0`).
- A rail symbol at a chip's power pin whose row carries a lying part on
  the same net stands straight up from the join a grid out. A bridge
  beside a flag box keeps its air whatever its length (softpower's R1,
  four grids).
- A flag on the far node of a lying part whose hang stands off that node
  runs on from the hang's join to the flag column on its own row; left to
  the router, codec's HP_R stood upright across the LHP row. Open: C7's
  two-line label under the AUXOUT1 row still sits over the LHP and RHP
  runs, which are laid after it; over it is row 22's run.
- A pasted block's terminals stay flags, and the placer already reads them
  as flags before it lays the side. Micro J's HP_OUT_L and HP_OUT_R were
  flagged; what failed was the label check: C13's label over the LHP row
  sent it past everything. A lying part now tries its labels under, then
  over, before it is sent out, and a run passing clear of its body is no
  crossing. A flagged far node runs on to its flag from the hang's join a
  grid out, not from the far tip.

Open:
- floating_in2: closed. M_ISEN reaches another block, and its flag
  on U1.7 was pinned after the side was drawn, from the block boundary,
  not `flag_pins`; `_place_many` now hands the block's boundary pins to
  each anchor's side first, and R1 stands inside the one flag column.
- A flagged row only the old path draws (a fork's node flag, two series
  parts on one row, a series part sharing its pin or its far net) still
  ends its flag past everything, at the edge plus two: highside-out's
  ISENSE, off the R6/R3/C1 fork on CS, stands apart from DIAG's column.

- A fresh build does not honour a transistor's face lines: softpower-fet's
  Q1 stood upright and R1 lay far out, so the block keeps its hand
  drawing.

Shelved: powerin-12-24v, retired (overbuilt, no design pastes it); its
spare-row pins went bare under the moved geometry (`route._net_port`).

## the export drawn on the public library

The export is drawn against `cloud-parts` as it is built: the small real
blocks and a reproducer apiece -- stock KiCad symbols, parts the tools
were not grown on. The flags and the rails it caught, each the way the rule
already leaned:

**A pin with no symbol of its own makes no rail row.** A cap declared on a
chip's rail pin shares that pin's one symbol (the shape; `own-symbol`
says so). `_level_rail_symbols` counted its tip as a head a grid above
itself, and the whole net's symbols came down to that phantom row: the
EEPROM's R1 landed four grids past its own far tip (`hang-to-rail`) beside R2
still on the rail row (`rail-height`), its text under the cap's. A pin the
placer has already wired is not a head. One with neither symbol nor wire
still is -- a hang off a top pin has yet to be drawn when this runs.

**A lead-in's flag is in the side's one column.** A part lying in from a chip
pin with its flag past it has its box pinned three grids off its own pin by
`place_ports`, while `_flags_column` lays the chip pins' boxes further out:
the difference stage drew INP at 2 out and INN at 5. `_lead_in_flags` moves
such a box onto the column once `_scoot` has settled it, or, on a side with no
column of its own, onto the furthest out of the lead-ins. A box only ever
moves further out -- inward is where the parts are -- and one the column
cannot take stays where it is. That is a lead-in of one part. A longer
one, a chain with a node of its own past its first part (an enable
divider past its series resistor, its legs standing down past the side's
columns), lies past every standing part and stands its flag at the
chain's end; the side's other flags keep their column inside it. A part
hanging off the lead-in's far node, at its flag (a source's termination
to ground past its series resistor), makes such a node too
(SCH_LEAD_IN_HANG_OWN_X=0 holds it to the column). Another lead-in's flag
standing in that chain's end column is there with it: the chains' ends are
one outer column, the pin flags' column inside it (the same block's OUT_N
and OUT_P, past the cross feedback's R3 and R7, in IN's column).
Brought out to the chain's end, a pin's flag crossed the hangs of the
rows between (`flag-column` reads it; SCH_LEAD_IN_OWN_X=0 holds both to
one column).

**A follower's output leaves on its own row.** `amp_entry`'s `follower` reads
like `through`: "in at that input, out along the output's own row". A plain
follower has no feedback row to be pinned to, so only one with a network of
its own showed it -- the Sallen-Key's OUT stood two grids over its output row.

**A pinned flag the placer left for the router to wire is not dropped.**
`place_ports` pins a block's terminal three grids out on the pin's own row and
leaves the wire to the router; `_place_many` carries it over marked drawn, and
`_wire_group`'s sweep for a port nothing reaches dropped it unasked.
`_cluster_port` then hung it wherever the net's wires allowed: the
comparator's OUT at the head of the bridge R3 lies on. The spot is handed to
`_cluster_port` to try first, so the flag joins the group's own wire there
rather than starting a second run from the tip, which puts a junction on the
tip. Only a spot straight out on the pin's line with no wire of the net
running through it is offered, so a mid-run name stays the cluster's.

**What holds a column is what stands in it.** `order-out`'s bare-side test
counted only the boxes `on_row_flags` returns, which leaves out a net carried
on to another anchor -- that is the flag column's question, not this one. The
window comparator's IN box stood in the first column at the end of its own row
and both halves read as a bare side with a six-column gap. And a part lying on
a flagged row with that row's own box past it is what the row carries,
whatever its far end is on: the Sallen-Key's feedback cap lies on the output's
row and OUT leaves past it.

**A node's box ends its row.** A terminal with no chip pin chose which passive
carried its box by refdes alone, so the Hall sensor's SENSE went to the cap
hanging off the node: it stood on end seven grids up the cap's column, came
back round the series resistor in four bends and left a junction on the cap's
tip (`clear`). A hang's pin ranks last among the passives (`blocks.sub_circuit`).

**A flag's wire leaves the run, not the tip.** Where the pin already carries a
run along the line to the port, the wire starts at that run's last vertex on
the line, a grid clear of the port and off every pin tip. From the tip it drew
the first grids twice and put a junction on the pin (the shunt reference's
VREF, `clear`).

**The three grids in front of a pin are the pin's against what would wall it
in, not against its own block.** A series part on the pin's net lies two grids
out on its row by the count, so `room` was a finding on every plain
series part: the Hall sensor's R1 on VOUT, the opto's R1 on LED_A, the pot's
R1 on WIPER, the Sallen-Key's C1 on OUT.

**A part between two supplies lies flat.** `check.rail_faces` asked one to
stand, and the Templates settled the opposite after that check was written:
"a part lying flat between two supply symbols, both standing up", usb-c D1 and
node-board D1, both signed, with `rail-to-rail` holding the shape. Nothing
stands up, so there is nothing for a ranking or a `face` line to decide.

**And a `face PIN up|down` the drawing cannot honour says so.** A line turns a
part the placer hangs or stands. One the drawing lays flat -- an op amp's
feedback or input row, a part between two supplies, the spare row -- keeps its
row, and the line then read as a bare "points left" on every build: the
transimpedance stage's photodiode feeds the summing node, so the input stack
lays it along its row. `rail_faces` names the shape that won and says to take the line out or
put the part where you want it with `sch edit`. Where the part does hang or
stand -- a chip's rail pin, a chain off a side pin, an end pin's column -- the
line is honoured as before.

**What a newcomer trips over.** Q (a transistor) and K (a relay) are drawn as
a chip is and there is no two-pin Q or K, so the refdes says enough and
`kind=` is not asked for (`model.classify_ref`; Y and RN still have to say). A
pin named on two nets says to join the two under one name or take the pin off
the one it does not belong on. A `bypass` line on a rail the block makes
(`flag +3V3 out`) is refused, saying that an out rail's caps are its filter's
and not decoupling and that `bypass CAP bulk` is the form for its bulk
cap; before, the placer dropped such a cap from the bypass columns and said
nothing.

**ERC.** KiCad calls an input pin undriven when nothing on the sheet drives
it, so every block drawn from a circuit file with `flag NET in` raised one. A
library folder already rates `pin_not_driven` a warning for the reason
`power_pin_not_driven` is one: what drives a terminal is whatever places
the drawing. The build now says that per finding, off the circuit file's own
flag lines, so an input on no terminal is still an error and KiCad's own
severity is untouched. `missing_unit` and `missing_input_pin` for an unused
half were already warnings and read as report lines.

KiCad calls two output pins on one net `pin_to_pin`, an error, and cannot
tell a short from a join the maker draws: an opto's VO pins 6 and 7 tied,
a bridge's two outputs paralleled, five inverters driving one pump cap,
two SDO pins taking turns on MISO, two config outputs held at ground. The
circuit file says which: `joined NET` on a line of its own (several nets
on one line read too) makes that finding a report line naming the line,
for a pair whose two pins are both on that net. Two outputs on a net no
`joined` line names still end the build NOT DONE, and a `joined` net with
fewer than two output pins on it is said as a circuit line.

## islands joined by flags

A block drawn as islands joined by flag boxes is never an end state. A net whose every pin is on the sheet is a
wire, and a reader must be able to follow the signal and the power path
with their eye. What the placer was missing, each read off the netlist and
nothing keyed on a part number:

**Two anchors a net joins stand together** (`templates.joined`,
`pinblocks._beside_offset`). Two anchors on one non-power net, every pin of
it on them or on the passives they draw and at most one such part of its
own, are one figure: the one whose shared pin leaves to the right stands on
the left, the other three grids past its drawing with its pin on that row,
and every net the two hold whole between them is a wire. Where the shared
pin leaves its symbol top or bottom (a FET's drain into the gate it drives)
the column is what meets the row, so the second stands under the first, and
the row to meet is where that pin's own run ends, a grid short of it: taken
at the tip the wire stepped, taken at the end it put a junction on the
hang's tip. Before, the two were islands and the router named each cluster,
so one net left on two boxes of the same name: motor-driver's OUT1 and OUT2
between the bridge and its terminal block, the high-side switch's GATE, the
low-side switch's LOAD.

The rule is for two drawings a signal alone holds together. Not for two
anchors on one supply -- a sensor and the header that feeds it is a
connector fan, a clamp beside its receptacle is a satellite, and standing
them by a signal net broke both. A connector and a chip whose one shared
supply net is ground are not on one supply (`templates.return_only`): the
connector feeds the chip nothing, it carries the chip's signals and their
return (a transceiver's bus pair on a terminal block with a ground pin, a
headphone amplifier's outputs on its jack), and the two stand together by
those nets. Read as on one supply they were islands, the block far under
the chip, each bus line on a box at both ends (`SCH_JOIN_RETURN=0` off).
Not where either reaches a third anchor on
a signal net (powerin-12-24v's VA, on its driver and both FETs): which two
of three stand together is not this rule's to say. Except a chain of three
or more like parts (one part number), each signal net between two of them
and the anchors a path through them -- addressable LEDs, each DOUT into the
next one's DIN, on one supply: each link says which two stand together, so
they stand in a row, each beside the one it follows, the links wires
(`templates.like_chain`). Two like parts keep the rule above. Not two transistors in a
loop (input-24v's Q1 and Q2 on SINK_B and SINK_E): a current sink or a
mirror is one figure already.

**A connector is wired to what it meets, not left an island.** Two connectors alone on a tile
stand facing each other (`pinblocks._conn_pair_block`): the first as filed, the second turned so
its wired pins face the first, and each net they share by one pin of each runs straight pin to
pin: the signals, or with no signal the one rail. Every ground pin of both runs to one bus in the
column between (`GND_OUT` from each side) and down to one symbol (`ground-bus` reads it as both
sides'); a shared rail's symbol stands on a riser off its row; a signal joining two pins of one
connector alone (a receptacle's D+ strapped to D-) is a loop a grid off those two tips. A connector whose wired pins are
one rail and its grounds, the rail going to one side pin of a chip (`pinblocks._feed_connectors`),
stands past the chip on that pin's side, facing it: the pin's row runs on into its rail pin as
one wire, with no rail symbol of the connector's own, and its grounds run to one bus and one
symbol. Where no turn lines the pins up, each is drawn alone as before.
A connector stood beside a chip by a join, each net between them one side pin of the chip and one
pin of the connector (`pinblocks._join_stance`), stands facing the chip: its wired pins all leave
toward the chip's, top to bottom in the order of the chip's own, the connector turned over where
it is filed the other way (a terminal block filed pin 1 on top, A on 1 and B on 2, beside a
transceiver whose B pin is over its A pin, stands pin 2 over pin 1); as filed the pair crossed
between them (hbridge-drv8870's OUT1 and OUT2 into its terminal block). The connector stands on
the side the chip's pins leave, whichever of the two the file names first. Its row is the chip's
pin's row pin to pin, the half cell a chip's pins stand off the grid kept, and each net that is
those two pins and nothing else is one straight wire tip to tip (`pinblocks._join_runs`); it
crosses wires only (the supply pin's riser to its bypass cap, the connector's own ground drop),
and a part, a text, a symbol, a flag or another wire's corner on the row leaves the net to the
router. The connector's ground symbols come down to the chip's ground
baseline, as a satellite's do. A `face` line on a pin of the connector keeps it as the line says;
a connector whose wired pins leave more than one side, or whose nets no turn puts in the chip's
order, stands as drawn. `SCH_JOIN_STANCE=0` off. A connector that shares ground alone with its
chip stands beside it only face to face: where it does not come to face the chip (the chip's pins
on those nets leave two sides, a `face` line holds the connector), or something stands on a row
that is its pin and the chip's alone (a flying capacitor's text over the outputs' rows), the
tile is placed again with the two apart, each net on its boxes as before (`pinblocks.place`,
`join_apart`).

**Chips beside chips.** Two chips (no connector, no transistor) on one supply
that hand a signal from one to the other stand together all the same: a net
between them carries an output into an input or a passive pin (a DAC's VOUT
into a comparator's +, a pot's wiper into an op amp's -), or two amplifier
outputs on one node (a wired-OR, below). Two inputs on one net (a shared chip
select, one sensor into two comparators) hand nothing over, and stay their
flags on each chip once the two stand together. The hand-off pins leave their
chips sideways; a chip whose pin on the net leaves top or bottom (a two-terminal
current source under the node it feeds) is no hand-off. The one whose pin
leaves to the right stands on the left, the other's pin on that row, the
hand-off one straight wire (max941-dac-threshold: the DAC, then the comparator,
VOUT into IN+). A chip with two pins on the net (VOUT and VFB) hands off from
the lower, where its own wire between them turns into the row. Where both pins
leave their chips on one side (a TLC5971's SDTO into the next one's SDTI, both
on the left), the second stands under the first, its pin in the first's pin's
column, and each hand-off runs out, down a lane past everything either drawing
holds on that side, and in; the net spanning the most rows takes the outer
lane, so two whose pins swap order (SDTO over SCKO above, SCKI over SDTI below)
nest without crossing (`pinblocks._hand_off_lanes`). The first in the file
stands on top. A `face` line on a pin of the hand-off keeps the two apart: the
line says where that pin points, which standing them together would undo.
Each chip keeps its own bypass cap and its own hangs. A satellite drawn apart
(its near side busy) holds neither chip back. SCH_CHIP_JOIN=0 off.
A pin the symbol files power_out (a reference's VOUT) is an output, whatever
the outline looks like. Hangs to ground or a rail on the hand-off net (a
reference's output cap and load resistor) stand off the wire as on any pin.
A chip's output handed to the other through one series part the other draws
(a reference's VOUT through an inverting stage's input resistor) is a
hand-off too: the first chip's pin on the row the part's free tip ends, one
wire; not for a net the block's `flag` line names (SCH_HAND_THROUGH=0 off).

**A transistor on a chip's side pin.** A transistor whose output is wired to
one chip's side pin and to nothing else (a FET pulling a supervisor's /MR
low) stands with that chip on their one supply: under the pin's run, as a
FET stands under a gate it drives, the net one wire up and in
(`templates.drives_pin`; SCH_DRIVE_PIN=0 off).

**A transistor and its chip are one figure.** A transistor and a chip on a
net that holds one pin of each, the chip's a side pin, and else only parts
hung from it to a rail or to ground, stand together and the net is a wire
(`templates.transistor_feeds`). A hang on that net whose rail is one the
transistor's other pins sit on is the transistor's (a pass transistor's base
resistor up to its emitter's VIN); any other is the chip's (the regulator's
input cap), and a bypass cap on a rail both are on takes the chip's side
pin. Where both pins leave their symbols the same way (the pass
transistor's base and the regulator's IN, both on the left) the transistor
stands over the chip, the two nodes on one column: the base resistor from
the rail down to the base node, the column on down to the IN row, the
input cap under it. A FET beside its driver stands with its gate on the
driver pin's row; when another of the driver's side pins takes the drain
(a sense pin), that row meets the drain's column a grid past its tip, and
where the pins' pitch puts it on the tip the FET stands down by the
difference and the gate's run takes the step (a run chip to transistor,
as chip to chip). A transistor whose collector or drain is on another
transistor's base or gate node stands under that node, its column past
the node's parts and their text, one wire up onto the node; where it
already stands with another part, the one whose base it is stands beside
it, its base row two grids past the collector's tip. A net a third
transistor or chip shares (a current-limit transistor on the pass
transistor's base) is a web and is drawn as before, and so is an op amp
on a transistor (a servo) and one of a pair. Off a base only a collector
or a drain counts (an emitter into the next base is a follower), and the
node's other parts hang to a rail, directly or through one more part.
SCH_Q_JOIN=0 off.

**A wired-OR stands one over the other.** Two amplifier sections driving one
net is the one shape where side by side is wrong: their outputs face away
from each other and the net left on two flags at opposite ends of the
sheet, which is what hid the wired-OR and the ERC error with it. The second
section stands under the first with the two outputs in one column, the
pull-up on it and the name leaving once (comparator-dual-window,
comparator-wired-or). It outranks the one-wire tie in both the placer and
the checker, read from one place, and a series part between the two inputs
(the window comparator's R2, the middle of its own divider) stands in a
column off the rows like any other part on them.

**A tie net the block's own `flag` line names keeps that one box**, at the
pin the boundary chose, and is a wire everywhere else. Left out of
`one_wire` the far anchor's pin was no one's and the router named its own
cluster.

**One net, one box on a side** (`pinblocks._join_named_twice`). Where two of
a part's pins on one net each ended in a box of the same name in one column,
the box nearest the chip stays and the other row joins its run on a grid of
vertical just inside it: a USB-C receptacle carries D_P on A6 and B6, D_N on
A7 and B7, and a box a pin read as two nets of the same name. A row that
goes on to a part of its own (rs485-port's /RE, ending on its pull-down), or
a box standing at its own x because the row could not reach the column, is
that row's and keeps its name.

**A filter between two rails is one figure** (`templates.rail_filter`,
`pinblocks._rail_filter_block`). A two-pin part between two supplies with
caps from either end to ground: the part lies flat, a supply symbol stands
up a grid out from each end, and that end's caps hang from the same joint,
the nearest under the end and the rest further out at the hang pitch, every
ground on one baseline. The symbol and the cap share the joint rather than
the tip, so no junction stands on a pin. Read part by part it was three
templates and three islands -- the bead rail-to-rail, each cap a bypass in a
column of its own under a rail symbol of its own (rail-ferrite,
repro-spare-row, filter-lc-input). `own-symbol` lets a cap under an end share
that end's symbol, as a made rail's node's pins share its; `decoupling-row`
leaves such a cap alone, since the tile is the filter and there is no chip.

**A boost reads like a buck with two parts swapped.**
 `is_output_filter` took the inductor of a buck -- the
part on a switch pin whose far end is a rail the block makes. On a boost
that part is the diode, and the inductor comes up to the switch node from
the rail that feeds the chip, so the hang on the switch pin (the buck's
catch diode, the boost's inductor) stands at the first column either way and
the part that carries the node on lies on the run past it. Before, the
inductor, the diode and the feedback resistor were three separate hangs and
+12V appeared four times (boost-ap3012, boost-lm2733).

**A rail the sheet makes is one column with or without a signal path.**
`made_rails` was asked only on a tile that carried one, so the half-supply
reference under a lone inverting stage drew as three islands: its divider
read part by part as two parts between two supplies, a symbol at every end,
the parts' text on their own symbols and +5V standing on VREF
(made-rail-half-supply). Without a path the column stands under the drawing,
level with its left edge; the checker asks `made_rails` the same way.

**A rail's own parts stand on its run** (`templates.bulk_on_a_rail_pin`). A `bypass
CAP bulk` cap whose rail the anchor has a pin on takes a column on that pin's run,
beside the declared caps, and shares its one symbol, instead of standing in the row
above the chip on a second symbol of its own -- an island on a net the tile already
draws. A rail the anchor has no pin on has no run to stand on and the cap keeps the
row. A rail on several pins of one end edge, and no other, runs up each pin's column:
the cap tees off the first of them its net line names, after that pin's own caps
(Every block's bypass bullet). The placer reads it in `bypass_columns` and `end_bypass`, the checker in
`row_caps` and `own-symbol`. motor-driver's VM: three symbols to one.

**The part that carries a made rail's current is an inductor, a fuse, a boost's
diode, or a series diode off a connector's pins** (the last since 11/27,
powerin-eurorack-10p: Templates, Series part into a rail). `is_output_filter` took only the inductor, so a protected input -- a
connector, a series fuse, the rail's bulk cap and a transient diode -- drew as three
columns, each on a +12V symbol of its own. A resistor on such a pin is a divider leg
and is still not taken. And the rail's own parts on that run are every two-pin part
from it to ground, not only what the survey calls a bypass cap, so the TVS hangs from
the run (conn-screw-protected, repro-face-ignored).

**A hang stands clear of the lane a run will travel over its column.** A part already
lying on the side whose near net is a terminal of the block runs out from its tip to
the flag column, over every column inside it; a body left on that row sent the run
round it in three bends and its box into a second column. The difference stage's R4
was on INN's row (opamp-difference, repro-flag-column). Two readings the same day let
the box then move: a lead-in's box may pass its own part's body, which sits at the very
tip the run leaves from, and its own run, which is the thing being lengthened.

**Four of the rules are held everywhere now** (`pinrules.PATH_ONLY`):
no-overlap, text-clear, symbol-clear and whole-segments. The drawings they
named have been brought to them, and the half-grid jog `whole-segments` read
as a stub is the library's own pins -- the half cell is KiCad's 50 mil and
762 public symbols carry a pin an odd number of half cells from their origin,
so a segment of half a grid is whole and shorter than that is the finding.
Two are still held to a tile with a signal path, and on the validation
circuits they found five things between them, of two shapes. Both shapes are
drawn right now, below.

## the bead inside a chip's tile, and the pull-up on an open drain

The last two shapes the validation sheets had wrong, and the five findings
`junction-clear` and `wire-clear` had left.

**A rail the drawing holds whole is a wire** (`templates.local_rails`). A power
net fed from another rail through one two-pin part, reaching nothing but one
anchor's top or bottom pin and the parts hanging from that node to ground, is
one node on this tile: the pin's own column, the cap teeing off it, the series
part standing at its head and the one symbol of the feeding rail past that
(`end-pin-column`). Drawn as a rail because the `power` line names it, an
ATmega's AVCC was a bead skewed between two symbols in the row over the chip,
the +3V3 bus run through the AVCC symbol, and AVCC standing twice
(mcu-atmega328-xtal); the same figure is wanted of any chip with an RC or a
bead on a supply pin (adc-rc-supply). Read off the netlist and nothing keyed on
a part number or a name, and cleared once, in `circuit.load`, so the placer,
the checker, the router and the writer read one answer -- the file's own
`power` line is untouched, and that is what the board reads.

That column is why the fed pin has to leave the symbol top or bottom. A supply
pin on a side has a row, not a column of its own, and a row carries the pin's
neighbours: made a wire, the buffer's +3V3_DRV ran twenty grids out between its
two output rows, a grid from each one's resistor, to reach a column past
everything on the side (one-wire-out, which is also where the file asks for the
rail-to-rail figure in so many words). There the rail keeps its symbols, and
they are what a reader follows it by. Nor is a rail the tile only passes on one
of these: two anchors on it, a `flag` line's terminal, a pin in another block,
or anything on the node that is not a two-pin part to ground keeps it a rail,
and so does a feed from a net that is itself a candidate -- with both ends
local the tile makes neither, and the figure is `rail_filter`'s.

The attempt placed the parts first and fought the port and router passes
afterwards: the fed pin had no symbol, `place_ports` gave it one, and made to
share the column's symbol the router re-took the net and named it three times.
Saying what the net *is* leaves every pass with nothing to argue about.

**A hang stands clear of what its row already carries**
(`pinblocks._row_vertical_k`). An open drain's pull-up is the first hang on the
output's row and the count gave it the first column off the tips -- which is
the output spine's, where a feedback part comes down, and where a second
section driving the same net sends its riser up. So the pull-up's join stood a
grid from the join the row already makes and its body a grid from the wire that
makes it (comparator-hysteresis, comparator-dual-window, comparator-wired-or).
The fix is the column count's floor: the first hang stands WIRE_BESIDE past
that column, in `next_k` and `next_col` and in `_scoot`, which pulled it back
in again. The other half of a wired-OR is cut out of each section's own
drawing, so `_place_many` reads it on the whole tile and hands it down
(`row_cols`), as it already hands down a return's riser.

**The gate stays, and here is what is behind it.** With both shapes drawn
right, `junction-clear` and `wire-clear` find nothing on any of the 64
validation circuits with `SCH_RULES_ALL=1` -- 860 of 860 checks met, 63 of 63
sheets clean. They were un-gated and that was put back: nine of the curated
test drawings still fail one or both, every one of them
before this change too (the base commit with `SCH_RULES_ALL=1` fails the same
nine). Un-gated, each becomes an `ALLOW` entry in test_pinrules, and nine
allowances buy less than the gate does. What they find, for whoever draws them
right next:

- a wire a grid from a part it does not end on: buck-ap63203-3v3 (+3V3 by C1),
  can-port (CANL by R3), floating_in2 (M_OUT1 by J1), highside-out (CL by R5),
  port-move (OUT by R1), rs485-port (B by R1), lfo (four), powerin-12-24v
  (four, and VC through a text);
- a junction on a pin's tip: can-port (L1 and R1 and R3), rs485-port (U1.6 and
  U1.7), powerin-12-24v (U1.10), and lfo's RATE half a grid from RV1.2's;
- two junctions a grid apart on one line: powerin-12-24v's VC, twice;
- the two inputs of one section in one column: howland-flags (IOUT off U1A.3
  and NEG off U1A.2).

## Rules

The rules `sch rules` checks, one line each, in `pinrules.RULES`' order;
The build holds this list and that tuple to each other both
ways, so a rule added or renamed in one place fails the suite until the
other follows (one rule, one home). The statement is the
rule's; the sections above and below say where it came from.

- `power-symbols`: Every block: power nets are rail and ground symbols, never a boxed name
- `flag-terminal`: islands joined by flags: a flag names a terminal of the block or a net leaving it, never a wire given up inside it
- `ground-bus`: Every block: one ground bus in the first column, each ground pin straight over, one symbol on the baseline
- `split-rails`: Templates, Ground the middle: a connector's + and - rails in, the caps stacked between the rows, ground the middle row
- `ground-baseline`: Hang to ground: every ground under the anchor on one baseline
- `rail-height`: every rail symbol on a side at one height, and a top pin's hang's symbol level with the sides' on its net; a pin with no symbol of its own makes no height
- `own-symbol`: each hang its own rail or ground symbol; a cap's ground its own
- `row-is-node`: every part on a pin's row stands or lies on that row; a column holds one up and one down
- `order-out`: buses, the bypass caps' columns, then what a flagged row carries, then the flag column, then every other column (a hang on an unflagged row clear of the flagged rows' runs may stand inside the flags); no bus, no gap, and a box that ends one of the anchor's rows holds the column it stands in
- `flag-column`: Every block: one flag column a side, never two, a lead-in's box in it with the chip pins'
- `one-bend`: Every block: a wire that bends more than once to reach its part is the finding; a pin tied round the body to its net's pin on the other side is that tie, not a bend to straighten
- `ugly-far-out`: Every block: a bridge takes the slot past everything on its side; a flying part (its two nets hold one chip's pins and parts across them, nothing else) may lie at its pins instead, past the buses and before every other column of the side, or under the body
- `one-wire`: Every block: chip, one series part, chip is one wire
- `bypass-column`: a declared cap on a side pin stands in its own column, ground on the baseline, its rail symbol on the rail row; a `beside` cap past the one before it on that pin, its head on the pin's row run on from that cap's column, one bend (a top or bottom pin's cap is `end-pin-column`'s)
- `decoupling-row`: Every block: only a bulk or undeclared cap stands in the row above the chip, its own symbols each way
- `bypass-apart`: Every block: a cap drawn apart stands under its own rail symbol over its own ground, the apart caps in one row on the tile's housekeeping baseline in the order of their lines, the supply pin carrying its rail symbol alone
- `hang-to-ground`: Template: a part standing from the pin's row down to a ground symbol
- `hang-to-rail`: Template: a part standing from the pin's row up to its supply symbol, its body over the top pin row
- `series-then-flag`: Template: a part lying on the pin's row, the flag past it on the row
- `twins`: Template: two chains of the same parts on neighbouring rows of one side stand column for column, each part over its twin, the upper's labels over it and the lower's under it
- `series-then-hang`: Template: a chain to a rail or ground stands in one column; an impure one lies, its hang at the far node
- `series-hang`: Template: the whole chain stands in one column off the pin, one part under the other
- `bridge`: Template: lies flat past everything on the upper row, the lower row with one bend or the U and a grid past the far tip back into it, labels over it; a comb's tooth on its own row, the shared row dropping into it; a second across the same pins over the first, each run one bend off the first's; a flying part at its pins is the same drawing there, its labels under it or before its end where a run stands a grid or two over it; under the body, each end one bend from its pin's run a grid past the tip
- `one-above-two-below`: Template: the divider, standing (legs in one column and FORK_PITCH out) or lying (legs in one column past the far tip)
- `rail-to-rail`: Template: lies flat in the row above the block, a symbol standing up at each end, on the tip's column or a grid out along the pin
- `connector-fan`: Template: a connector's pins leave on straight horizontal runs
- `end-pin-column`: a top or bottom pin's chain stands on the pin's column, its symbol beyond; two or more hangs the same way share one tee and one row off it; a top pin's hang back to ground stands its ground level with the chip's own
- `flag-anchor-hang`: a hang whose pin is a flag stands under the block, the flag lying into its foot
- `output-filter`: diode down at the first column, inductor on the run, caps at the pitch, the rail over the last
- `feedback-rows`: Op amp rows: the feedback and input stacks share one top row
- `junction-clear`: no junction on a pin's tip (but a bridge's tee) or within a grid of one; two junctions on one line stand two grids apart, unless each is a pin's own join and the pins' pitch is what sets them
- `no-overlap`: no part's body or text overlaps another part's
- `text-clear`: a part's text stands a grid clear of the body of the part beside it, and its labels off its own body
- `symbol-clear`: no rail symbol or flag stands on a part, its pin ends or its text
- `path-wire`: a net with every pin on the sheet that links the sections of one signal path, returns along it or feeds a branch off it, is a wire, never a flag; the wire into an op amp's summing node runs in line with its feedback row; a return off a transistor's end pin is as short and straight as its node allows: one straight wire onto the node's column where the part hanging there can lift, else rising on the near side of the node when that column is clear; a return off an amplifier's output never runs past its node and back while the node's own column is clear; a wire coming to an op amp's output node from past its feedback row joins it at the output spine's head
- `wire-clear`: a wire running alongside a two-pin part it does not end on stands two grids from the part's line; no wire runs through a text or a symbol; the signal wires of two inputs of one section never stand in one column (a riser and a quiet net's drop going the other way do: `inputs-one-column`). The through half (a wire across a text's glyphs, or through a rail symbol or flag it does not end on) is held on every tile, a signal path or none; the rest stays a path tile's
- `whole-segments`: no wire segment shorter than a grid, the half cell a pin off the grid asks for excepted, and no wire doubling back on itself
- `lead-straight`: every wire leaves a pin's tip along the pin, straight, for a grid before it bends; the half cell a pin off the grid asks for stays as whole-segments has it. Held on every tile, a signal path or none
- `symbol-lead`: a rail or ground symbol or a flag stands at the end of a grid of its own straight wire, never on a run's corner or tee, on a run going on, or on a pin's tip with a wire leaving it; an upright symbol's lead is a riser, not the row it ends, but for one a grid out on its pin's stub with no room under it for a riser. Held on every tile
- `rail-end-up`: a three-pin part's end pin that hangs to a supply points up, the hang straight over it
- `ref-under-row`: an amplifier hanging under its feedback row carries its reference over its value under the body, never between the row's text and the body
- `pair`: two transistors joined at their tails, or the two halves of one dual on one supply, stand side by side the same way up, tails level; the tail, and the nets of an amplifier that servoes one of them, are wires
- `amp-entry`: the row runs through an amplifier whose signal enters the input that carries no feedback (a non-inverting stage, a follower): its flag or the next section stands on its output's own row, never at the head of its feedback row
- `inputs-one-column`: Every block: an amplifier's riser off one input and the drop off the other to its quiet net's symbol, going the other way, turn on one column
- `made-rail`: a rail a divider makes on the sheet is one column: the part to its supply over the node, the parts to ground under it side by side, the rail's one symbol on the node

Not checkable by geometry, and said so in every report:

- not checkable: `looks`: a drafter's look is a judgement, recorded in review.txt; `sch review --from` files it
- not checkable: `no-dot-on-rail-crossing`: the dot is KiCad's junction, written by kicad_out and absent from layout.json; a sheet-side check would read the .kicad_sch's junction list
- not checkable: `feedback-rows (derivation)`: the rows' order of placement is the placer's; only the outcome, one shared top row, is geometry
- not checkable: `bus-stepped-out-and-said-so`: 'the build says so' is a report line of one build; the checker re-derives what holds the first column from the drawing instead

## by construction, and a checker

On a header whose R4 and R5 share one +3V3 symbol, tied by a horizontal
wire five grids over J2's own: the placer draws it right, and the
checker says so, rather than a round of looks finding it each time: the
score says all pin blocks met, or names the one that is not.

The rule: each hang to rail gets its own rail symbol, as neighbouring
ground hangs each get their own ground symbol on one shared baseline,
and every rail symbol on a side reads at one height.

**Each hang its own symbol, one rail height a side.** In `_side`,
`stack` pins every chain end's symbol as the placer's own and writes its
stub, so no port claim and no router join (`route._bus_or_port` folded R5
onto R4's stub) can undo it. `_rail_row` is the side's one rail height:
the rail hangs' row, five over the body top, raised for a chain
taller than the room over the top pin row. The up chains, the bypass
columns, a fork's up leg and, on a side that carries a rail hang (or when
the chip has cap columns), the bare buses' symbols all stand on it.
Decided here: a side with no rail hang keeps its buses a grid over the
top pin row, as the canonical stepper's right side has them while its
left side's R4 and C4 stand five over the body; the line lifted a
bus for cap columns only, and this generalises it to rail hangs. The
signed hang-to-rail exemplar shows the two heights and will read as moved
by `sch regress`; it is left for a rebuild.

**One ground baseline under the anchor, whatever stands down off it.**
`_place_one` lowers the baseline for the tallest chain to ground off a
side pin (`_ground_reach`, the mirror of `_rail_row`) and for a standing
fork's legs. A chain counts when it is reached through one series part
lying on the pin's row (a doubler's diode and reservoir cap past the pump
cap on CAP+) and a side pin's bypass cap counts as a chain of one under `ground level`: both
stand from the side's bottom row like a hang off the pin. The baseline is on the grid (a body bottom off it put a bus's
symbol a fifth of a grid under the hangs'); a tact switch's dogleg lands
its symbol on the line, not a grid under a tip. A fork's ground legs stand
with their feet level on the baseline: the tallest keeps its near end a
grid under the node, as the signed divider has it; a shorter leg's stub
from the node grows; when the baseline lies lower than the fork's natural
feet, every leg's stub grows. Decided here: "Grounds aligned" and "one
shared baseline" outrank the one-grid stub, which was measured off a
divider of equal legs. A chip's own bottom ground pin keeps its symbol a
grid past its tip unless the design says `ground level`: then it comes
down to the lowered baseline too, level with a side pin's chain to ground
(a lamp-test switch on COM past the OUT flags). A design line, since the
level moves drawings already signed (`SCH_GROUND_LEVEL=0` ignores it).
Brought down, the chip's ground pins share one symbol where they stand
together: stacked pins on one tip take one symbol, and pins a grid or two
apart on the bottom edge, nothing wired between them, run a grid under
their tips onto the first pin's column, one branch to one symbol on the
line. Under the line a bottom supply pin's cap to ground, standing from
that pin's node row below the side's baseline, brings the baseline down to
its symbol, every other ground with it.
An amplifier or a comparator drawn as a triangle, with its caps apart and
its own ground on its bottom pin, takes that pin's symbol for the line, as
a transistor does, lowered only as far as its chains ask: a hang to ground
off an input stands as far under its node as a pull-up off it stands over
(`SCH_TRI_BASELINE=0` leaves GND_BELOW's line).

**The placer leaves nothing inside a block to the router.** The
decoupling row's stubs, a flag-anchor hang's and a chain block's end
symbols, and an output filter's feedback from a pin on the chip's far
side (over the top, clear of whatever stands there -- a row cap and its
symbol -- and down to the node) are the placer's. A block of passives
alone flags the stand-in anchor's own pin, not the first passive pin by
name. A block of several anchors hands its boundary flags to each
anchor's side before the side is drawn (floating_in2, above). A column
past the flags never scoots inside the flag column's widest box plus two.

**Series then hang: which form.** The Templates entry (a part lying, a
second standing from its far end) and the rule (a chain to a
rail or ground stands in one column) disagree; the later rule and the
signed series-then-hang sheet win. A pure chain stands in one column; a
chain whose inner node carries more (a flag, a clamp, a third pin) lies,
its hang standing at the far node. The checker accepts either form by
that test.

**Flags.** A chip pin's flag belongs in the side's one column. A flag on
a net no chip pin carries -- a fork's node flag, the far end of two
series parts on one row -- lies at the end of its node's row, as the
signed one-above-two-below sheet has SENSE; the checker reports it as a
node flag and does not count it against the column. Where the node's row
goes on past it to other parts (two series parts on one row, the inner
node flagged), the row's end is the outer node's: the inner flag tees off
its run a grid short of the next tip (off the node's own tip when the
next is a grid on) and stands two grids up, or down where up is taken.
A chip pin's own flag whose line goes on through a series part to that
part's flag (an output, its load resistor out to the load's flag) is
the same: never past the part on its row, it taps its node aside, the
stub clear of every text and of the node's hangs. A box tapped off a
run that goes on to another anchor (a satellite's run, named for the far
side's pins) is not the column either.

**One tee per join.** A section's sub-drawing can flag a pin that the
next section's run then reaches by wire (a follower's output run on into
the inverter's input resistor, whose far end the inverter's drawing had
flagged). The run is the node; the flag stands off it, teed on where it
stood (or the nearest spot a grid off every tip and two off any other
join) and two grids up, or down where up is taken -- the node flag's
drawing above; a flag on the run's corner is the run's end, and stays. A
flag of the same name the run's piece already carries is the same
terminal twice, and goes. Two wires of one net that leave one end over
the same stretch are one run, the second teed on where they part, when
that takes a dot off a tip (or out of a grid of one, or of another dot)
and puts none on another pin: two runs that make no such dot draw the
same picture and stand. A join that landed within two grids of another
join on its line, the pins' own pitch excepted as `junction-clear` has
it, is searched again off those cells, and lands there only when the
second landing is clear of every tip and join; onto the tee itself is a
cross, one dot, and stands. Two rail pins of one chip
side by side (a buffer's bandwidth pin tied to V-) share the part's one
symbol: the pin place_ports gave it carries it, its stub two grids long,
and the other pin runs out a grid and over to tee on a grid out
(`sch/tidyjoins.py`, `route._join_or_port`; `SCH_TIDY_JOINS=0`,
`SCH_RAIL_JOIN_TEE=0`, `SCH_JOINS_APART=0` turn each off).

**`sch rules DESIGN [--tile NAME] [--json]`** (`sch/pinrules.py`) holds
build/sch/layout.json, or a Layout the placer just made, to every rule
geometry decides: per tile, per rule, pass or fail with the ref, the pin
and the spot in grids, then `pin blocks: N of M rules met on K tiles`. A
rule counts once per tile it reaches. The rules: power-symbols,
ground-bus (in the first column, or held -- re-derived from the drawing,
not from the build's report), ground-baseline, rail-height, own-symbol,
row-is-node (and one part up, one down a column), order-out, flag-column,
one-bend, ugly-far-out, one-wire, bypass-column, decoupling-row,
hang-to-ground, hang-to-rail, series-then-flag, series-then-hang,
series-hang (a chain block too), bridge, one-above-two-below,
rail-to-rail, connector-fan, end-pin-column, flag-anchor-hang,
output-filter, feedback-rows (the shared top row, the op amp rows' one
outcome). Not checked by geometry, and said so in the report: the
drafter's look; the dot on a same-rail crossing (KiCad's junction, written
by kicad_out and absent from the layout); the op amp rows' derivation;
"the build says so" for a stepped-out bus. The exemptions the checker
knows are this file's own: the bridge's lower row (one bend or the U), a
tapped flag's stub, a bootstrap cap's hook, an out rail's feedback over
the top, a follower's loop, a run from chip to chip. The placer's reading
of each part (`templates.survey`) is the checker's, so the two never
disagree about what a part is, only about where it stands.
Each rule is held to a drawing that meets it and a copy bent against it,
and the placer to each change above, by the suites the build runs.

Every circuit of that corpus built whole passes every rule, but two with
faults older than this: can-port's C1 goes to the spare row and its
second resistor per half lies over the first one's pin, and keys' J1.B4A9
is bare. (can-port's fresh build was refused by the netlist guard, on main
too: a clamp's row ran from its node straight out to the
flag column, and D1's CANH row from R1.1 ran back through L1 over L1.4;
the router's dodge of it put J1.1's run on L1.4's wire. A clamp's row is
now laid only from a node whose run out passes no other net's pin and no
body; a line with none keeps its flag, and the clamp rises to a run
already drawn.) On the INA226 breakout,
LOAD and I2C pass; MONITOR is the library block's drawing, its ground bus
three out from, and the checker says so.

**Later, from the library sweep.** The checker run over every
library block (1107 of 1138 rules before these) turned up corners the
rules had not named; decided here, each the way the placer already
leaned where it leaned at all.

- *Two pins of the chip on one flagged net.* When the row ends in the
  column -- nothing on the net but the chip and its hangs, rs485's DIR
  with R4 to ground -- the second pin's flag joins the column; the
  boundary named one pin and the other's row ended in the router's label
  at its own x, two DIR columns. When the row runs on to a series part or
  another anchor (powerin-protected-rail's three sources on SRC, out to
  D1), the other pins tie into that run a grid out, the router's stub,
  not a name each.
- *Both rows a bridge spans tee their flags off the row* (tc-max31855's
  TC_N sat boxed on its row, mid-wire, the run going on past it to C2).
- *A bridge's slot is measured against what stands beside its rows.* The
  hub's crystal is six grids long and lies with its near end over the DN2
  boxes' reach two rows down, as `_bridge.keep_air` means it ("no box
  beside it: the old spacing stands"); the checker counts a box or a part
  within a grid of the rows the bridge and its loop take. A crystal's pins
  are off its own axis; the checker takes the two wired pins.
- *Chip, one series part, chip is one wire among more than two anchors
  too.* The far anchor's spot is tied beside the series part before the
  shelves are laid (`_one_wire_spots`), the pair one block to arrange, so
  nothing else is dealt the spot; expo-ss-3v3's R12 runs U1A's output into
  Q1B's base on one row. The ruling is read whole: nothing on the net
  but the far anchor's own hangs. A second series part into the node
  (expo-rail's R13 from VB1) or a bridge off the far anchor's pin (expo-2t's
  R14) would lie where the wire runs -- tied, the router looped over it --
  so those nets stay label pairs, and the checker's one-wire rule is
  `_one_wire`'s own selection, nothing looser.
- *A tee's run off an end pin's column is measured from where it leaves
  the column* (expo-rail's C3, the last tee, ends the column's own wire,
  which turned up the pin first).
- *A row whose flag tees off it is not the column's.* It runs on (a
  bridged row, the tapped shape), and its hang stands past the flags like
  an unflagged row's (the PMOS's SRC row with R6 at twelve out).
- *The spare row is placed against the claims of what stands* (`reclaim`
  before `_spare`; svf-lm13700's R13 had landed on R1's label).
- *A column never scoots inside a bus plus two* (buck-lmr16030's R3 slid
  inside the VIN bus when a bridge's text widened the edge).
- *An out rail's symbol on its own row is not a bus* for the order out
  (sensor-supply-out's VSENS over D1).
- *A satellite's shared pins leave its drawing, so nothing else may hang
  on them.* A chip with a part from a shared pin to another of its pins is
  no satellite (svf-lm13700's U2B: C2 across its 6 and 7; once the looser
  one-wire reading no longer kept U1B out of the satellites' reach, U2B
  stood beside it, C2 became a second series part on pin 7's row, and R5
  went to the spare row); nor one with a part on another pin of the side
  toward its host, which carries the shared runs alone.
- *A satellite whose shared pins face both ways loops its far pins back.*
  An op amp with its - input on a digital pot's wiper and its output on
  the pot's B end (the pot as its feedback divider) stands beside the host
  by the side holding more of its shared pins, its left when level, the
  top near pin on its host pin's row. Each far pin's run goes out two
  grids, under the satellite's drawing, back across the gap and up a riser
  to its host pin's row (`_satellite_loops`); a net the block names leaves
  from a box past the tee on the far pin's row, the amplifier's output.
  Nothing else may hang on a far pin. `SCH_SAT_LOOP=0` turns it off.

What the sweep leaves failing, by name: parts the placer sends to the
spare row (boost-ap3012-oled's C3, env-ota's R6, vca's R4,
water-input-top's R22, svf-bjt's), which the checker reports as off their
rows and out of the column -- the spare row is the placer saying it found
no slot, and the finding stands until it does; and the LM13700's half-grid
pins (svf, vca, env-ota: rows at y = -12.5), which no part on the grid can
lie on. Both are older than this and are the next work.

## One home per rule, and the library is not test material

Not every design is equally valid to hold a rule to: a drawing the tools
never made is a specimen, not a fixture.

**Where a rule lives.** Its statement: the `## Rules` index above and
`pinrules.RULES`, one line each, held to each other by
`test_the_doc_and_the_checker_name_the_same_rules`. Its numbers:
`sch/pinspace.py`, the one spacing table, read by the placer and the
checker (GND_OUT through END_PAST, the pitches, and what were literals:
SYM_PAST, LONE_BELOW, BRIDGE_TURN, BRIDGE_UNDER, COLUMN_GAP,
COLUMN_GAP_TAPPED). What a part is: `templates.py` -- the survey, and the
classifiers the checker used to import from the placer: `clamps`,
`out_rails`, `is_output_filter`, `net_of_far`, `rail_name`, `faces_said`,
`chain`, `one_wire`, and the three tests both sides re-derived:
`chain_block`, `stand_in`, `is_bootstrap`. Which parts make a unit's
feedback network and where the unit is: `networks.py` (`unit_pair`,
`unit_network`, `unit_nets`, `network_parts`, `unit_networks`). Where a
part stands: the placer. Whether it got there: the checker, which imports
no placer code -- shared data, never shared procedure. Per case:

- shared as classification (moved): the eleven names above; the checker
  and the placer cannot disagree about what a part is, only where it stands;
- checked by outcome instead of re-derived: `feedback-rows` (the two
  stacks' top rows read off the placements, not `_misaligned_tops`), the
  ground bus's held column (`held`: what stands in the first column on the
  drawing, not the placer's claims map at placement time), the row caps
  and the filter parts (built from the shared classifiers plus where the
  cap stands);
- the checker's own, on purpose: the geometry of every rule.

**The build asks the checker.** Every curated circuit of the corpus is
built whole and required to meet every
rule that reaches it, nothing bare, spared or dropped, and no wire over a
foreign pin; `ALLOW` names the known exceptions, dated, each with its
reason and the rules it may fail, and `test_the_allow_list_is_still_needed`
retires an entry the moment the placer earns it. `BENDS` holds one
deliberately broken drawing per rule, and a meta test holds that table to
`RULES`. The tests that pinned grids off the canonical sheets are retired
where a rule now covers them -- twenty in test_pinblocks, sixteen in
test_pinblocks_by_construction, four in test_connector_turn, two each in
test_bypass_columns and test_flag_anchors, one each in test_one_wire and
test_series_hang, and test_end_chain_on_pin_column whole (it read the
library) -- and kept where they guard what no rule sees: a face line
turning a chip, a draw line across two anchors, a tap that shorted two
nets, the survey's reading lines, an out rail's symbol past the buses, a
second down net's own symbol, a hang that found no column after the
output filter, the node columns' packing order, the op amp rows beyond
their shared top, the faders' grid, the satellite arrangement, the
writer's labels, the edit verbs, netlist safety. A kept number is a name
from pinspace, so a spacing change moves the test with the placer.

**The exemplars.** `examples/pin-shapes` holds one circuit file per template: the
rule drawn alone on a small anchor, which `sch rules` names as the precedent for a
part it judges. They are the drawings to read when a rule below is unclear. A block
library of your own goes in `library/blocks`; no tool writes into it.
