# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The spacing of a pin block, in grids: the one table the placer draws by and
the checker reads by.
docs/pin-blocks.md says where each came from.
"""

GND_OUT = 2.0        # the first column, grids from the pin tips: whoever the count gives it to, ground first, then a rail, then the first part or flag. The one place to try another number
FLAG_FIRST = GND_OUT + 1.0  # a turned flag's nearest column off a chip's pins on a side with a bus: the one past the first, which is the bus's; with no bus the flag may take the first
COL_PAST = 2.0       # a part's column, grids past the last bus. On a side with no bus nothing is past: the first part takes the first column
FLAG_IN = 2.0        # the flag column, grids past what stands inside it (flags in), text included; with nothing inside and no bus it takes the first column
GND_BELOW = 6.0      # its symbol, grids below the body's bottom edge
GND_NEAR = 3.0       # the same in a grid of alike anchors when nothing stands down off one
END_TAP = 4.0        # an end pin's tap (a top or bottom pin's flag): its tip this many grids past the outermost flagged pin of the edge, where nothing stands
RAIL_FIRST = 2.0     # first rail bus past the ground bus
RAIL_STEP = 4.0      # between rail buses
JUNCTION_DOT = 1.2   # a junction dot's diameter, mm (KiCad's own is 0.91): a joined crossing reads apart from a plain one (bigger)
RAIL_ABOVE = 1.0     # a rail bus symbol, grids above the side's top pin row
WIRE_BESIDE = 2.0    # a wire running alongside a standing or lying part it does not end on: grids from the part's own line, so a return's riser never hugs the hang beside it
HANG_PITCH = 5.0     # between standing parts: a body and its text
HANG_FIRST = 5.0     # first standing part past the last bus
HANG_RAIL_ABOVE = 5.0  # a rail hang's symbol, grids above the body top
FORK_PITCH = 6.0     # a divider's second leg past its column (the reference sheet: C1 six right of R2)
SERIES_W = 3.0       # a lying part's slot
FLAG_PAST = 3.5      # the flag column past the last thing inside it
UGLY_PAST = 6.0      # a bridge past the last thing on a side with no flag column
UGLY_AIR = 1.5       # between the widest flag box's end and a bridge's near end
TAP_ROOM = 7.0       # room on a tapped run for its flag box, between the last standing part and the series part
DECOUPLE_ABOVE = 9.0  # the decoupling row's centre above the body top
DECOUPLE_PITCH = 5.0
DECOUPLE_IN = 1.0    # first cap, grids in from the body's left edge
END_FIRST = 2.0      # an end pin's first tee row, grids past its tip (or past its flag's tap)
END_STUB = 4.0       # the column's own part past the tip when nothing tees off: _ends' stub
END_PAST = 3.0       # the column's own part past the last tee row: a lying part's text clear
FB_DECOUPLE = 7.0    # the decoupling row's centre over a unit's top feedback row
SYM_PAST = 1.0       # a hang's own symbol, grids past its far tip the way the pin points
LONE_BELOW = 2.0     # a second down net on one pin: its symbol, grids under the pin's row
MADE_RISE = 2.0      # a made rail's symbol, grids up (or down) its own riser off the node's stub
SYMBOL_RISER_ROOM = 2.5  # a grid of riser, a rail or ground symbol's stem and its bars: what a symbol on a riser takes off its row. A row of another net nearer leaves it on its pin's stub (a transformer's centre tap)
BRIDGE_TURN = 1.0    # a bridge's lower-row U turns this far inside the near end (the reference sheet)
BRIDGE_UNDER = 1.5   # and runs this far under the lower pin's row
COLUMN_GAP = 1.0     # between neighbours standing in one column, tip to tip
COLUMN_GAP_TAPPED = 2.0  # when the node between them carries a flag, or a part's pins leave its side

LEAD = 1.0           # a wire's straight run off a pin's tip before its first bend (Every block: never a corner on the tip)


def lead_out() -> bool:
    """The lead is drawn: the placer stands the part or the bend a grid further along the pin's
    line and the router leaves a tip straight for a grid. `SCH_LEAD_OUT=0` turns it off."""
    import os
    return os.environ.get("SCH_LEAD_OUT", "1") != "0"
