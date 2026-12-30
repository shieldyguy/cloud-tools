# tools: a hardware toolchain

`sch`, `pcb`, `sim`, `parts` and the rest. `tools` (bin/tools) lists every tool with its one-line
docstring, `tools NAME` prints its manual, `NAME --help` its verbs and `NAME VERB --help` one verb;
`manifest` is the registry. Every verb that writes ends with a `next:` line and an `undo:` line.
README.md has the map: where to start for a sheet, a board, a part or a simulation.

One EDA and one simulator: KiCad files and ngspice. Nothing here calls, names or needs another
application, and nothing a design job runs opens a network connection.

Two things sit beside it:

- The Braid build of KiCad at `~/kicad` (10.99, the Braid and Route Field routers), the only KiCad
  the tools need: kicad-cli, and kipy (its `kicad-python`) as the Python way in; no `pcbnew` module.
- cloud-parts at `~/cloud-parts` (`$CLOUD_PARTS`): 12,066 parts with a parameter table read from
  their datasheets and KiCad's own symbols, footprints and STEP models. Its PDFs are
  cloud-datasheets beside it (optional). Its AGENTS.md says how to use it on its own.

The tools read a parts library in their own layout, a view of cloud-parts:
`parts library import $CLOUD_PARTS --into VIEW [--datasheets DIR]`, then `PARTS_REPO=VIEW` and
`PARTS_LIB=VIEW/kicad`. A part is named by its MPN. Find one with `parts find KIND "CONDITION"`
(`parts find --help`), or cloud-parts' own `cloud-parts find`, which reads the same table. Nothing is
fetched: set `SCH_NO_FETCH=1`, and no verb here offers to fetch.

`examples/` is the circuit-file format written out: eight small blocks that build as they stand,
and one file per drawing rule in `examples/pin-shapes/`. Read `examples/led-indicator.txt` first,
then `sch help-format`. There are no tests here: they run where this export is built, not in it.

A job starts at `sch status DESIGN`: it says what kind of design it is, whether the folder is in
shape (`sch adopt DESIGN`), and the next command. A sheet is drawn by `sch/docs/pin-blocks.md`; a
board is placed by `pcb/docs/sections.md` and routed by `pcb/docs/routing.md`, with routing itself
through `pcb astar`. A changed tile or board stays open until it is looked at: `sch review DESIGN`
and `pcb review BOARD` print the packet, `--from FILE` files the answer, and only a filed answer
signs. Done means signed.

On a Linux machine the image is built by `bash ~/tools/cloud/bootstrap.sh` (finds ~/kicad and
~/cloud-parts, imports the view, installs everything, writes the environment, ends with the
doctor's table); `--check` for the table alone. Elsewhere `bin/setup-python` builds the venv the
shims run. Those two are the only steps that reach the network, and only while the image is built.
