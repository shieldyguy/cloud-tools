# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch over MCP: a drawing comes back as a picture in the tool result.

A build prints its tile paths, and a path can be read past: a
tile went out unopened and a `block` line was reported as a move.
A picture inside the result is part of the answer.

    sch        any verb, as `sch ARGS`: its output, then each tile the
               call changed as a picture, at most four
    sch_look   one window onto a design: a block, a refdes, or X,Y,W,H
    pcb        any pcb verb: its output, then a window around each part
               it moved, at most four, or the whole board when it
               changed copper and moved no part; a put, no picture
               (its text names the window), with --look its crops
Each tool call runs in a fresh python (`--call`), and each verb in its own
process under that, as the terminal does. The server holds no sch or pcb
code past its start: a merge to main is in the next call, where a
long-lived server once hashed tiles with the morning's code and refused
every drafter answer as "this tile changed" (thermo run 2). No
module global carries from one call to the next (FLAG_KIND).
Only the tool names, the schema they list and their descriptions are fixed
when the server starts; an argument added since is passed to the child all
the same (faders).
A tile changed when `review.tile_hash` of its SVG changed; the banner and
report lines drawn into a tile do not count. `--rewire` and `--fresh`
redraw the whole sheet and send no pictures.

    claude mcp add --scope user sch -- PYTHON -m sch.mcp_server
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_PICTURES = 4
WIDE = 1200                 # px; a KiCad tile comes out 1791 wide, about 2,600 tokens as it is
PNG = b"\x89PNG\r\n\x1a\n"

SCH_DOC = (
    "Run an sch verb on a schematic design and see what it drew; [\"status\", DESIGN] first. `args` is the command line after "
    "`sch`, with absolute paths, e.g. [\"edit\", \"/Users/me/tools/library/blocks/flow-hall-pulse\", "
    "\"move C1 0 -1\"]. Returns stdout, stderr and the exit code, then each tile the call changed as a "
    "picture, at most four. [\"--help\"] lists the verbs; [\"edit\", \"--help\"] explains one. edit moves "
    "one part and keeps every other wire; build --rewire and --fresh route every net again. `parts_repo` (every "
    "tool takes it) is the parts repo the verbs read, as PARTS_REPO in a shell; the server itself sees none.")
PCB_DOC = (
    "Run a pcb verb on a board and see what it changed. `args` is the command line after `pcb`, with "
    "absolute paths, e.g. [\"put\", \"/Users/me/Desktop/node board/kicad/node board.kicad_pcb\", \"move J1 5 0\"]. "
    "Returns stdout, stderr and the exit code, then a picture around each part the call moved, at most four, "
    "or the whole board when it changed copper but moved no part; put returns no picture: its text carries what its checks found, the window "
    "of what it moved, and in next: the [\"look\", ...] line that draws that window; [\"put\", BOARD, LINE, \"--look\"] returns the close crops of what the line moved "
    "and what stands within 2 mm, the plain picture with the silk; "
    "look and where send their own picture. Every look prints `pcb look` lines for the same window another way (silk off, pours, a layer alone): "
    "run them here as [\"look\", ...], each comes back inline, under a second or so; looking again whenever something is hidden is part of looking. [\"--help\"] lists the verbs "
    "and the order on a fresh board; a verb that wrote ends with next: and undo: lines. Place a board by sections: "
    "[\"blocks\", BOARD, \"--group\", NAME, REF, ...] makes one logical section a KiCad group, laid out and wired alone off the "
    "board (where, put and tuck keep to no edge round a section staged off it), then moved in whole with "
    "\"move NAME DX DY\" and nudged; the procedure and why is ~/tools/pcb/docs/sections.md.")
BOARDS = (".kicad_pcb",)
MOVED = (
    re.compile(r"^(\S+)\s+\(\s*-?[\d.]+,\s*-?[\d.]+\)\s+-?[\d.]+ deg .*->"),      # put: REF (x, y) deg side -> (x, y) ...
    re.compile(r"^\s+(\S+)\s+(?:tucked|placed|parked)\b.*\bat \("),                # tuck: a row with "at (" moved
    re.compile(r"^\s+\+\s+(\S+) at \("),                                           # update: a part added
)
INSTRUCTIONS = (
    "Schematics and boards. Start any drawing or board job with sch [\"status\", DESIGN]: it says what "
    "kind of design it is, whether it is in shape (sch [\"adopt\", DESIGN] brings it there), and the next command. "
    "Verbs run through `sch` and `pcb` and return what they drew as pictures; [\"--help\"] lists the verbs, "
    "[VERB, \"--help\"] explains one. A sheet is drawn by ~/tools/sch/docs/pin-blocks.md: before any drafting read "
    "its opening and the first steps of The procedure, and the drawing lines in `sch help-format`; `sch build` places by "
    "the rest. Whenever a tile fails, `sch rules DESIGN --tile NAME` names the rule it breaks by the doc's name for it. A changed tile or board stays open until it is looked at: `sch review DESIGN` "
    "gives the packet, and `sch review DESIGN --from FILE` files the answer. Done means signed. "
    "Placement goes by sections (~/tools/pcb/docs/sections.md); a whole board is routed by ~/tools/pcb/docs/routing.md. "
    "The server sees no PARTS_REPO: a design on another parts repo passes it as `parts_repo` to every tool.")
LOOK_DOC = ("One picture of a schematic design's drawing. `design` is the design folder, absolute; "
            "`what` is a block name, a refdes, or X,Y,W,H in mm. Nothing is written into the design; "
            "keep=true files the PNG in build/sch/.")


def _cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "sch.cli", *args], capture_output=True, text=True)


def _project(args: list[str], design: str = ""):
    from .project import project
    for c in ([design] if design else []) + [a for a in args[1:] if not a.startswith("-")]:
        p = Path(c).expanduser()
        if p.exists():
            try:
                return project(p)
            except (Exception, SystemExit):     # project refuses with SystemExit: past a bare
                continue                         # `except Exception` it took the server down (thermo)
    return None


def tile_hashes(pj) -> dict[str, str]:
    from . import review
    if pj is None or not pj.tiles.exists():
        return {}
    return {p.stem: review.tile_hash(p) for p in sorted(pj.tiles.glob("*.svg"))}


def changed(before: dict, after: dict) -> list[str]:
    return sorted(t for t, h in after.items() if before.get(t) != h)


def _narrow(png: Path) -> bytes:
    """The PNG's bytes, no wider than WIDE (sips, which every Mac has)."""
    try:
        w = int(subprocess.run(["sips", "-g", "pixelWidth", str(png)], capture_output=True, text=True).stdout.split()[-1])
    except Exception:
        return png.read_bytes()
    if w <= WIDE:
        return png.read_bytes()
    with tempfile.TemporaryDirectory(prefix="sch-mcp-") as tmp:
        out = Path(tmp) / png.name
        subprocess.run(["sips", "-Z", str(WIDE), str(png), "--out", str(out)], capture_output=True)
        return out.read_bytes() if out.exists() else png.read_bytes()


def _picture(pj, tile: str, since: float) -> bytes | None:
    """KiCad's own render of the tile when this call made it, else the engine's."""
    for png in (pj.tiles / "kicad" / f"{tile}.png", pj.tiles / f"{tile}.png"):
        if png.exists() and png.stat().st_mtime >= since:
            return _narrow(png)
    return None


def _said(args: list[str], r, tool: str = "sch") -> list[str]:
    text = [f"$ {tool} {' '.join(args)}", f"exit {r.returncode}"]
    if r.stdout.strip():
        text += ["--- stdout", r.stdout.rstrip()]
    if r.stderr.strip():
        text += ["--- stderr", r.stderr.rstrip()]
    return text


def run(args: list[str], design: str = "") -> list[tuple[str, object]]:
    """The `sch` tool without the SDK: [("text", str), ("image", png bytes), ...]."""
    pj = _project(args, design)
    before = tile_hashes(pj)
    since = time.time()
    r = _cli(args)
    text = _said(args, r)
    if any(a in ("--rewire", "--fresh") for a in args):
        text.append("tiles: the whole sheet was redrawn, so no pictures; sch_look shows one block")
        return [("text", "\n".join(text))]
    moved = changed(before, tile_hashes(pj))
    if not moved:
        text.append("tiles: none changed")
        return [("text", "\n".join(text))]
    pics: list[tuple[str, bytes]] = []
    for t in moved:
        if len(pics) >= MAX_PICTURES:
            break
        data = _picture(pj, t, since)
        if data:
            pics.append((t, data))
    rest = [t for t in moved if t not in {n for n, _ in pics}]
    if pics:
        text.append("tiles changed, pictures below: " + ", ".join(n for n, _ in pics))
    if rest:
        text.append("also changed, not shown: " + ", ".join(rest) + "; sch_look shows one")
    return [("text", "\n".join(text))] + [("image", d) for _, d in pics]


def look(design: str, what: str, px: float = 10.0, keep: bool = False) -> list[tuple[str, object]]:
    """The `sch_look` tool without the SDK. The picture comes back in the
    answer, drawn in a scratch folder removed after: a look writes nothing
    into the design (the read-only reviewer's look left
    build/sch/look-TC.png in thermo). keep=True files it where
    `sch look` does, build/sch/look-WHAT.png."""
    since = time.time()
    with tempfile.TemporaryDirectory(prefix="sch-look-") as tmp:
        safe = "".join(c if c.isalnum() or c in "_+-" else "_" for c in what)
        args = ["look", design, what, "--px", str(px)] + ([] if keep else ["-o", str(Path(tmp) / f"look-{safe}.svg")])
        r = _cli(args)
        lines = r.stdout.strip().splitlines()
        path = Path(lines[-1]) if lines else None
        if r.returncode == 0 and path and path.suffix == ".png" and path.exists() and path.stat().st_mtime >= since:
            return [("text", f"{what} in {design}" + (f": {path}" if keep else "")), ("image", _narrow(path))]
        text = _said(["look", design, what], r)
        if path and path.suffix == ".svg":
            text.append("no picture: rsvg-convert is not on PATH, so look wrote only the SVG")
        return [("text", "\n".join(text))]


def _pcb_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "pcb.cli", *args], capture_output=True, text=True)


def _put_looks(stdout: str, since: float) -> list[Path]:
    """The crops a `put --look` line drew (tiles/look-put-N.png), in the order it printed them."""
    out = []
    for l in stdout.splitlines():
        q = Path(l.strip())
        if q.name.startswith("look-put-") and q.suffix == ".png" and q.exists() and q.stat().st_mtime >= since:
            out.append(q)
    return out


def _board_of(args: list[str]) -> Path | None:
    for x in args[1:]:
        p = Path(x).expanduser()
        if p.suffix.lower() in BOARDS and p.exists():
            return p
    return None


def moved_refs(stdout: str) -> list[str]:
    refs: list[str] = []
    for line in stdout.splitlines():
        for pat in MOVED:
            m = pat.match(line)
            if m and m.group(1) not in refs:
                refs.append(m.group(1))
    return refs


def _last_png(stdout: str, since: float) -> Path | None:
    pngs = [Path(l.strip()) for l in stdout.splitlines() if l.strip().endswith(".png")]
    return pngs[-1] if pngs and pngs[-1].exists() and pngs[-1].stat().st_mtime >= since else None


def _pcb_look(board: Path, what: str | None = None) -> bytes | None:
    since = time.time()
    # a part's window at pcb look's default is an 80 px sliver on an 0603; 10 mm at 20 px/mm shows its copper
    png = _last_png(_pcb_cli(["look", str(board)] + ([what, "--margin", "10", "--px", "20"] if what else [])).stdout, since)
    return _narrow(png) if png else None


def pcb_run(args: list[str]) -> list[tuple[str, object]]:
    """The `pcb` tool without the SDK: [("text", str), ("image", png bytes), ...]."""
    board = _board_of(args)
    before = board.read_bytes() if board else None
    since = time.time()
    r = _pcb_cli(args)
    text = _said(args, r, tool="pcb")
    if args and args[0] in ("look", "where"):
        # both draw a tile and write nothing: where's is the map of its ranked spots
        png = _last_png(r.stdout, since)
        if png:
            return [("text", "\n".join(text)), ("image", _narrow(png))]
        text.append(f"no picture: {args[0]} wrote no PNG (rsvg-convert missing, or the window was refused)")
        return [("text", "\n".join(text))]
    if board is None or not board.exists() or board.read_bytes() == before:
        text.append("board: unchanged")
        return [("text", "\n".join(text))]
    looks = _put_looks(r.stdout, since) if args and args[0] == "put" else []
    if looks:
        # put --look drew close crops of what the line moved and what stands by it: those are the answer
        got = [(q.stem, _narrow(q)) for q in looks[:MAX_PICTURES]]
        text.append("board changed, put's look below: " + ", ".join(n for n, _ in got))
        return [("text", "\n".join(text))] + [("image", d) for _, d in got]
    if args and args[0] == "put":
        # a put draws nothing unless --look asks; its next: line names the look of what it moved
        text.append("board changed, no picture: put draws none without --look")
        return [("text", "\n".join(text))]
    refs = moved_refs(r.stdout)
    shown = refs[:MAX_PICTURES] if refs else [None]
    pics = [(ref or "board", _pcb_look(board, ref)) for ref in shown]
    got = [(n, d) for n, d in pics if d]
    if got:
        text.append("board changed, pictures below: " + ", ".join(n for n, _ in got))
    missing = [n for n, d in pics if not d] + refs[MAX_PICTURES:]
    if missing:
        text.append("also moved, not shown: " + ", ".join(missing) + "; pcb look BOARD REF shows one")
    return [("text", "\n".join(text))] + [("image", d) for _, d in got]



# ---- the look, run by the server ------------------------------------------
#
# Only these two tools sign. The server prints the packet, starts the
# reviewer as its own headless Claude (no Bash, no MCP, file tools confined
# to the folders the packet's pictures live in), and files the answer
# in-process. A builder never writes the reviewer's brief and cannot sign
# its own work through the CLI: --drafter left both CLIs, after a
# month of builders paraphrasing rules to the drafter and filing for it.

TOOLS = {"sch": run, "pcb": pcb_run, "sch_look": look}


def call(name: str, kwargs: dict) -> list[tuple[str, object]]:
    """Tool NAME run in a fresh python on the checkout's code as it is now."""
    with tempfile.TemporaryDirectory(prefix="sch-mcp-") as tmp:
        out = Path(tmp) / "result.json"
        # stdin is the MCP stream in the server: the call reads its arguments from a pipe instead
        r = subprocess.run([sys.executable, "-m", "sch.mcp_server", "--call", name, str(out)],
                           input=json.dumps(kwargs), capture_output=True, text=True)
        if not out.exists():
            return [("text", f"the {name} call died, exit {r.returncode}:\n{(r.stderr or r.stdout).strip()[-2000:]}")]
        return [(k, base64.b64decode(v) if k == "image" else v) for k, v in json.loads(out.read_text())]


def _take_parts_repo(kwargs: dict) -> None:
    """`parts_repo`, any tool's: the parts repo its verbs read, as PARTS_REPO is in a shell. The server
    is started once by Claude Code with an empty environment, so no PARTS_REPO a session sets reaches
    it; the argument carries it to this call and every verb it runs (the clean-sheets pilot's view).
    Taken here, in the fresh child, so a server started before the argument existed passes it too."""
    import os
    repo = kwargs.pop("parts_repo", "") or ""
    if repo:
        os.environ["PARTS_REPO"] = str(Path(repo).expanduser())


def _answer_call(name: str, out: Path) -> None:
    """The child half of call(): run the tool, write its parts to OUT."""
    kwargs = json.loads(sys.stdin.read())
    _take_parts_repo(kwargs)
    try:
        parts = TOOLS[name](**kwargs)
    except SystemExit as e:
        # project() refuses with SystemExit; it is the answer, not a crash (thermo)
        parts = [("text", f"refused: {e}")]
    out.write_text(json.dumps([[k, base64.b64encode(p).decode() if k == "image" else p] for k, p in parts]))


def server():
    """The MCP server, its five tools. An argument the tool's signature here does not name still
    reaches the child, which runs the checkout's code as it is now: the faders gates sent
    `answers` to a server started before the relay merge, its argument model dropped the unknown
    field, and every gate call went through a shell script until the server restarted."""
    import contextvars
    from mcp.server.mcpserver import Image, MCPServer
    extra = contextvars.ContextVar("extra", default={})

    class Server(MCPServer):
        async def call_tool(self, name, arguments, context=None):
            tool = self._tool_manager.get_tool(name)
            known = set(((tool.parameters if tool else None) or {}).get("properties", {}))
            token = extra.set({k: v for k, v in (arguments or {}).items() if k not in known})
            try:
                return await super().call_tool(name, arguments, context)
            finally:
                extra.reset(token)

    server = Server("sch", instructions=INSTRUCTIONS)

    def content(name, **kw):
        # the arguments this start's signature knows, and every one it does not, as the caller sent them
        kw = {**extra.get(), **kw}
        return [p if kind == "text" else Image(data=p, format="png") for kind, p in call(name, kw)]

    @server.tool(name="sch", description=SCH_DOC, structured_output=False)
    def sch_tool(args: list[str], design: str = "", parts_repo: str = ""):
        return content("sch", args=args, design=design, parts_repo=parts_repo)

    @server.tool(name="pcb", description=PCB_DOC, structured_output=False)
    def pcb_tool(args: list[str], parts_repo: str = ""):
        return content("pcb", args=args, parts_repo=parts_repo)

    @server.tool(name="sch_look", description=LOOK_DOC, structured_output=False)
    def sch_look(design: str, what: str, px: float = 10.0, keep: bool = False, parts_repo: str = ""):
        return content("sch_look", design=design, what=what, px=px, keep=keep, parts_repo=parts_repo)

    return server


def main() -> None:
    server().run()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--call"]:
        _answer_call(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
