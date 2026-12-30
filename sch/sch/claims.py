# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Space claims. The sheet is a grid of 1.27 mm cells. Anything placed —
a symbol with its pins and text, a port with its name — claims the cells
under its bounding box, and a claim may never cover a claimed cell. Wires
run through unclaimed cells only; two wires of different nets may cross
at right angles and may not share a cell otherwise.

That is the whole rule. Placement asks `free()` before it commits, and
routing is an A* search over the same map, so a drawing that comes out
of this module cannot have two things on top of each other.
"""
from __future__ import annotations

import heapq
import math

CELL = 1.27
TEXT_CLEAR = 0.25   # mm a wire keeps outside a text box that already carries its 0.2 pad
Cell = tuple[int, int]

# The wire budget. One place, used by the placer's reachability probe and
# the router alike, so a slot the placer accepts is a slot the router wires.
REACH = 70          # cells: a pin farther than this from its net is ported, not wired across the sheet
MAX_LEN = 44        # cells: a longer wire is a port pair, not a snake...
MAX_STRAIGHT = 80   # ...unless it is nearly straight (two bends or fewer): a drop to the ground row
SEARCH_LIMIT = 4000 # A* expansions before giving up


def bends(path) -> int:
    return sum(1 for a, b, c in zip(path, path[1:], path[2:]) if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]))


def wire_ok(path) -> bool:
    """A found path the router would actually draw."""
    return path is not None and len(path) <= (MAX_STRAIGHT if bends(path) <= 2 else MAX_LEN)


def _c(v: float) -> int:
    # cells are centred on grid points, like cell_of
    return math.floor(v / CELL + 0.5 + 1e-6)


def rect_cells(rect) -> list[Cell]:
    x0, y0, x1, y1 = rect
    return [(i, j) for i in range(_c(x0), _c(x1 - 1e-6) + 1) for j in range(_c(y0), _c(y1 - 1e-6) + 1)]


def cell_of(x: float, y: float) -> Cell:
    return (round(x / CELL), round(y / CELL))


def center(c: Cell) -> tuple[float, float]:
    return (c[0] * CELL, c[1] * CELL)


class Claims:
    def __init__(self):
        self.owner: dict[Cell, str] = {}
        self.wire: dict[Cell, dict[str, set[str]]] = {}      # cell -> net -> {"h","v"}
        self.wire_of: dict[Cell, dict[str, int]] = {}         # cell -> net -> layout wire index
        self.tips: dict[Cell, str] = {}                        # pin tip cells: a wire may only end here
        self.tip_net: dict[Cell, str] = {}                     # tip cell -> net; foreign wires keep one cell away
        self.lanes: dict[Cell, str] = {}                       # a pin's way out: wires yes, claims no
        self.loops: dict[Cell, str] = {}                       # a feedback wire's path: the same, and no pin's lane displaces it
        self.keep_out: frozenset = frozenset()                 # cells one search may not enter (see _enterable); empty between searches
        self.text: dict[Cell, list] = {}                       # cells owned only for text -> its boxes; a wire that clears them passes

    # --- parts and ports ---------------------------------------------
    def free(self, rect, ignore: set[str] = frozenset(), net: str | None = None,
             lanes_ok: set[str] = frozenset(), skip: set = frozenset()) -> bool:
        for c in rect_cells(rect):
            if c in skip:
                continue
            o = self.owner.get(c)
            if o is not None and o not in ignore:
                return False
            if c in self.wire:
                return False
            lo = self.lanes.get(c)
            if lo is not None and lo not in ignore and lo not in lanes_ok:
                return False
            lo = self.loops.get(c)
            if lo is not None and lo not in ignore and lo not in lanes_ok:
                return False
            # nothing lands on or next to another part's pin tip
            # nothing lands on another part's pin tip, and a port keeps a
            # cell away from any tip of a different net
            if c in self.tips and self.tips[c] not in ignore:
                return False
            if net is not None:
                for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
                    tn = self.tip_net.get(n)
                    if tn is not None and tn != net and self.tips.get(n) not in ignore:
                        return False
        return True

    def lane(self, tip: tuple[float, float], d: tuple[float, float], owner: str, max_len: int = 16) -> None:
        """Reserve the free run in front of a pin, up to the first claim."""
        c = cell_of(*tip)
        dc = (int(round(d[0])), int(round(d[1])))
        for k in range(1, max_len + 1):
            n = (c[0] + dc[0] * k, c[1] + dc[1] * k)
            if n in self.owner or n in self.tips:
                break
            self.lanes[n] = owner

    def hold(self, rect, owner: str) -> None:
        """Reserve a rect the way `lane` reserves a run: a wire may cross
        it, a part may not land on it. What is already owned stays owned."""
        for c in rect_cells(rect):
            if c in self.owner or c in self.tips:
                continue
            self.lanes[c] = owner

    def claim(self, rect, owner: str) -> None:
        for c in rect_cells(rect):
            self.owner[c] = owner
            self.text.pop(c, None)

    def claim_text(self, rect, owner: str) -> None:
        """A text box: every cell it touches is owned, so no part lands on
        it, but the box is kept, so a wire whose segment clears it may pass
        (`_clears_text`). A cell a body already owns stays the body's."""
        for c in rect_cells(rect):
            if c in self.owner and c not in self.text:
                continue
            self.owner.setdefault(c, owner)
            self.text.setdefault(c, []).append(rect)

    def release(self, owner: str) -> None:
        for c in [c for c, o in self.owner.items() if o == owner]:
            del self.owner[c]
            self.text.pop(c, None)
        for c in [c for c, o in self.tips.items() if o == owner]:
            del self.tips[c]

    def lift(self, owner: str) -> None:
        """`release`, and the net of each tip that goes: a part or port lifted in the middle of a
        command list leaves no tip of its net behind for the next command to stand beside."""
        for c in [c for c, o in self.tips.items() if o == owner]:
            self.tip_net.pop(c, None)
        self.release(owner)

    def open_tip(self, tip: tuple[float, float], d: tuple[float, float], owner: str, net: str | None = None) -> None:
        """A pin tip: its cell and the one beyond it stay unclaimed so a
        wire can arrive; the tip cell itself may only be a wire's end, and
        wires of other nets keep one cell away from it."""
        c = cell_of(*tip)
        beyond = (c[0] + int(round(d[0])), c[1] + int(round(d[1])))
        for k in (c, beyond):
            self.owner.pop(k, None)
            self.text.pop(k, None)
        self.tips[c] = owner
        if net is not None:
            self.tip_net[c] = net

    def bounds(self) -> tuple[int, int, int, int]:
        cs = list(self.owner) + list(self.wire)
        if not cs:
            return (-40, -40, 40, 40)
        return (min(c[0] for c in cs) - 24, min(c[1] for c in cs) - 24,
                max(c[0] for c in cs) + 24, max(c[1] for c in cs) + 24)

    # --- wires ---------------------------------------------------------
    def add_wire(self, net: str, pts: list[tuple[float, float]], index: int) -> None:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            a, b = cell_of(x1, y1), cell_of(x2, y2)
            d = "h" if a[1] == b[1] else "v"
            if d == "h":
                cells = [(i, a[1]) for i in range(min(a[0], b[0]), max(a[0], b[0]) + 1)]
            else:
                cells = [(a[0], j) for j in range(min(a[1], b[1]), max(a[1], b[1]) + 1)]
            for c in cells:
                self.wire.setdefault(c, {}).setdefault(net, set()).add(d)
                self.wire_of.setdefault(c, {})[net] = index

    def net_cells(self, net: str) -> set[Cell]:
        return {c for c, nets in self.wire.items() if net in nets}

    def route(self, net: str, start: Cell, start_dir: Cell, goals: dict[Cell, Cell | None],
              allow: set[str], limit: int = SEARCH_LIMIT, start_dirs=None, lead: int = 1, loose_dirs=None,
              arrive_lead: int = 1) -> list[Cell] | None:
        """A* from `start` (leaving in `start_dir`) to any cell in `goals`
        (value = required arrival direction, or None). Cells owned by
        anything not in `allow` are walls; a foreign net's wire cell can
        be crossed straight through at right angles only. `lead` is how
        many cells the wire runs straight out before it may turn: two, a
        grid, keeps a corner off a pin's tip (Every block). Where no path
        leaves that way, `loose_dirs` with a one-cell lead is tried before
        giving up: a wire with a corner on a tip beats a flag. `arrive_lead`
        is the same at the far end, for a goal with an arrival direction (a
        symbol or a flag): two, a grid, and the wire runs straight into it for
        a grid before its last corner (`symbol-lead`); where no path arrives
        that way, the one-cell arrival is tried before giving up. Returns the
        cell path or None."""
        tries = [(start_dirs, lead)]
        if loose_dirs is not None and (lead > 1 or set(loose_dirs) != set(start_dirs or [start_dir])):
            tries.append((loose_dirs, 1))
        arrivals = [arrive_lead, 1] if arrive_lead > 1 else [1]
        for dirs, ld in tries:                  # the tip's lead before the arrival's
            for al in arrivals:
                got = self._route(net, start, start_dir, goals, allow, limit, dirs, ld, al)
                if got is not None:
                    return got
        return None

    def _route(self, net, start, start_dir, goals, allow, limit, start_dirs, lead, arrive_lead=1):
        if not goals:                   # nowhere to arrive; the heuristic below is min() over goals
            return None
        # a goal with an arrival direction, arrived at straight for `arrive_lead` cells: the
        # search ends that many cells short of it, arriving the same way, and the cells on
        # to the goal are added after (each one enterable, the goal itself as a goal)
        tail: dict = {}
        if arrive_lead > 1:
            moved = {}
            for g, a in goals.items():
                if a is None:
                    moved[g] = a
                    continue
                run = [(g[0] - a[0] * k, g[1] - a[1] * k) for k in range(arrive_lead - 1, 0, -1)] + [g]
                pre = (g[0] - a[0] * (arrive_lead - 1), g[1] - a[1] * (arrive_lead - 1))
                # the goal's own claim (a flag's padded box) does not wall its own lead
                mine = allow | ({self.tips[g]} if g in self.tips else set())
                if pre == start or pre in goals or not all(self._enterable(c, net, a, mine) for c in run[1:-1]) \
                        or not self._enterable(g, net, a, allow, goal=True) or not self._enterable(pre, net, a, mine):
                    continue
                moved[pre] = a
                tail[pre] = (run[1:], mine)
            goals = moved
            if not goals:
                return None
        bx0, by0, bx1, by1 = self.bounds()
        pq, best, came = [], {}, {}
        between: dict = {}
        for sd in (start_dirs or [start_dir]):
            run = [(start[0] + sd[0] * k, start[1] + sd[1] * k) for k in range(1, max(1, lead) + 1)]
            if any(c in goals or not self._enterable(c, net, sd, allow) for c in run[:-1]):
                run = run[:1]                  # no room for the lead: a cell, as before
            first = run[-1]
            between[sd] = run[:-1]
            pq.append((len(run) - 1, len(run) - 1, first, sd, 0))
            best[(first, sd)] = len(run) - 1
            came[(first, sd)] = None
        heapq.heapify(pq)
        expanded = 0
        while pq:
            f, g, c, d, bends = heapq.heappop(pq)
            if best.get((c, d), 1 << 30) < g:
                continue
            expanded += 1
            if expanded > limit:
                return None
            if c in goals and (goals[c] is None or goals[c] == d) and \
                    (self._enterable(c, net, d, tail[c][1]) if c in tail else self._enterable(c, net, d, allow, goal=True)):
                path = [c]
                k = (c, d)
                while came[k] is not None:
                    k = came[k]
                    path.append(k[0])
                path.extend(reversed(between.get(k[1], [])))
                path.append(start)
                return path[::-1] + (tail[c][0] if c in tail else [])
            if not self._enterable(c, net, d, allow):
                continue
            here_foreign = self._foreign_wire(c, net)
            for nd in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if nd == (-d[0], -d[1]):
                    continue
                if here_foreign and nd != d:
                    continue            # crossing a foreign wire: straight only
                n = (c[0] + nd[0], c[1] + nd[1])
                if not (bx0 <= n[0] <= bx1 and by0 <= n[1] <= by1):
                    continue
                turn = 0 if nd == d else 1
                # a step along a reserved loop path costs half: the wire
                # follows the loop the placer drew for it
                step = 0.5 if n in self.loops else 1
                # a lane half a grid off the 2.54 mm grid costs a quarter more.
                # Pins stand on the grid, and a run one cell off it steps back
                # sideways at every pin it meets (svf-bjt-3v3's BP and RESFB)
                if n not in self.loops and (n[1] if nd[1] == 0 else n[0]) % 2:
                    step += 0.25
                ng = g + step + 3 * turn
                key = (n, nd)
                if ng < best.get(key, 1 << 30):
                    best[key] = ng
                    came[key] = (c, d)
                    h = min(abs(n[0] - gc[0]) + abs(n[1] - gc[1]) for gc in goals)
                    heapq.heappush(pq, (ng + h, ng, n, nd, bends + turn))
        return None

    def _foreign_wire(self, c: Cell, net: str) -> bool:
        w = self.wire.get(c)
        return bool(w) and any(n != net for n in w)

    def _clears_text(self, c: Cell, d: Cell, allow: set[str]) -> bool:
        """The step into `c` along `d` is the segment between two cell
        centres; it clears when it enters no text box kept in either cell,
        by the collision check's own rule (strictly inside) with TEXT_CLEAR
        to spare. Text of a part the net may touch is not in the way."""
        a = (c[0] - d[0], c[1] - d[1])
        (x1, y1), (x2, y2) = center(a), center(c)
        for k in (a, c):
            if self.owner.get(k) in allow:
                continue
            for bx0, by0, bx1, by1 in self.text.get(k, ()):
                bx0, by0, bx1, by1 = bx0 - TEXT_CLEAR, by0 - TEXT_CLEAR, bx1 + TEXT_CLEAR, by1 + TEXT_CLEAR
                if y1 == y2 and by0 < y1 < by1 and min(x1, x2) < bx1 and max(x1, x2) > bx0:
                    return False
                if x1 == x2 and bx0 < x1 < bx1 and min(y1, y2) < by1 and max(y1, y2) > by0:
                    return False
        return True

    def _enterable(self, c: Cell, net: str, d: Cell, allow: set[str], goal: bool = False) -> bool:
        # `keep_out`: cells one search leaves to the net's own reserved line -- the columns
        # inside a summing spine or a follower's loop, so the turn stands where the line does
        # (pinblocks._hold_inside). Empty but for that search, like `walls`
        if c in getattr(self, "keep_out", ()):
            return False
        o = self.owner.get(c)
        if o is not None and o not in allow and c not in self.text:
            return False
        if (c in self.text or (c[0] - d[0], c[1] - d[1]) in self.text) and not self._clears_text(c, d, allow):
            return False
        if c in self.tips and not goal:
            return False
        for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
            tn = self.tip_net.get(n)
            if tn is not None and tn != net:
                return False
        w = self.wire.get(c)
        if not w:
            return True
        mine = net in w
        if mine:
            # `walls`: cells of the net's own run a join may not run along to reach
            # a farther join (route._apart_retry); empty but for that one search
            return goal or c not in getattr(self, "walls", ())
        if goal:
            return False
        # foreign net: pass only at right angles to every wire already here
        my = "h" if d[1] == 0 else "v"
        return all(my not in dirs for n, dirs in w.items())


def path_to_points(path: list[Cell]) -> list[tuple[float, float]]:
    """Collapse a cell path to polyline vertices at direction changes."""
    pts = [center(path[0])]
    for a, b, c in zip(path, path[1:], path[2:]):
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            pts.append(center(b))
    pts.append(center(path[-1]))
    return [(round(x, 4), round(y, 4)) for x, y in pts]
