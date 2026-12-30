# tools: sch, pcb, sim and friends (export)

Read this first if you are an agent. This folder is an export of a private
hardware toolchain: command-line tools that draw schematics from a circuit
file (`sch`), read, place, route-assist and check KiCad boards (`pcb`),
simulate a circuit file with ngspice (`sim`), and a parts librarian
(`bin/parts`). It carries no git history and no part data of its own. It
stands on three things beside it: the Braid
build of KiCad, astar (the board router, `github.com/shieldyguy/astar-router`),
and cloud-parts, a parts library of 12,066 parts with KiCad's
own symbols, footprints and STEP models and a parameter table read from the
datasheets (its PDFs are cloud-datasheets). `LICENSE` and `NOTICE` say how
it is licensed; `THIRD-PARTY.md` lists what it depends on.

**One EDA, one simulator.** Everything here reads and writes KiCad files and
runs ngspice. No other CAD and no other application is called, named or
needed.

## Layout

| Path | What |
|---|---|
| `sch/` | the `sch` package: circuit file to KiCad sheet, edits, review; `sch/README.md`, `sch/docs/pin-blocks.md` |
| `pcb/` | the `pcb` package: KiCad board reading, placement, copper verbs, DRC wrappers; `pcb/README.md`, `pcb/docs/routing.md` |
| `sim/` | the `sim` package: ngspice benches with requirements as ranges |
| `packages/lcsc2kicad/` | the part record (`part.json`'s models) and the KiCad library writer that sch, pcb and `parts` import |
| `lib/` | shared modules (`parts_cache`, `netlist`, `ratings`, `units`) the tools and `bin/` import |
| `bin/` | the shims (`sch`, `pcb`, `sim`) and stand-alone tools (`parts`, `netlist-check`, `netlist-resolve`, `tools`, `setup-kicad`, `setup-python`) |
| `skills/`, `agents/` | skills and agent definitions that drive the tools |
| `cloud/` | bootstrap and doctor for a Linux machine, run when the image is built |
| `examples/` | worked circuit files: eight small blocks, and one per drawing rule in `examples/pin-shapes/` |
| `pcb/rules/` | JLC fab-rule templates, the data `pcb rules` reads |
| `manifest` | the tool registry `bin/tools` reads (paths assume this folder is at `~/tools`) |

`CLAUDE.md` and `AGENTS.md` are the agent notes, worded for this export.
`vendor/kicad-footprints/` holds five of KiCad's own footprints (a fiducial,
mounting holes) that pcb places and `parts library import` copies into the
library; they are KiCad's, under their own license (`NOTICE.txt` there).

## The map: where to start

`bin/tools` lists every tool with one line each; `tools NAME` prints that
tool's manual, `NAME --help` its verbs, `NAME VERB --help` one verb. A verb
that writes ends with a `next:` line and an `undo:` line. Read those before
reading source.

- **A design** is a folder: `docs/NAME.txt` is the circuit file (the source
  of truth), `kicad/` holds the sheet and board, `build/` everything the
  tools make. Any job starts with `sch status DESIGN`: it says what kind of
  design this is, whether the folder is in shape (`sch adopt DESIGN` brings
  it there) and what the next command is.
- **A sheet.** Read `sch/docs/pin-blocks.md` first — its *Every block*, *The
  procedure* and *Templates* sections are the drawing rules, and
  `sch rules DESIGN --tile NAME` names the rule a tile broke. The circuit
  file's format is `sch help-format`, and `examples/` is eight of them
  written out: copy one into `DESIGN/docs/DESIGN.txt` and build it.
  `examples/pin-shapes/` is the same again, one file per drawing rule, each
  the rule alone on a small anchor. `sch build DESIGN --for kicad` draws
  it; `sch review DESIGN` prints the packet for the look and
  `sch review DESIGN --from FILE` files the answer, which is what signs a
  tile. Done means signed.
- **A board.** Read `pcb/docs/sections.md` for placement and
  `pcb/docs/routing.md` for copper (`pcb/docs/routing-detail.md` has the reasons). `pcb seed NAME.kicad_sch` makes the board,
  `pcb --help` is one line per verb grouped by the question it answers, and
  `pcb review BOARD [--copper] --from FILE` signs it. The router is
  astar: `pcb pour BOARD --add NET LAYER` draws ground's and each rail's pour,
  then `pcb astar BOARD` routes the board and prints KiCad's DRC on it.
- **A part.** `parts find KIND "CONDITION"` searches the library by its
  values (`parts find --help` lists every kind and column); `parts PART`
  prints one part's pins, ratings and datasheet; `parts library` says what
  the shared KiCad library holds. A part is named by its MPN.
- **A simulation.** `sim DESIGN` runs the circuit file against the bench in
  `docs/sim.txt` through ngspice; `sim help-bench` is the bench format.
- `agents/` holds two agent briefs (`reviewer`, `router`) and
  `skills/board-review` a netlist review that runs one agent per net.

## Install

Python 3.10 or newer. Everything installs from this folder:

    python3 -m venv .venv && . .venv/bin/activate
    pip install -e ./packages/lcsc2kicad -e ./sch -e ./pcb -e ./sim pytest numpy scipy openpyxl pydantic "mcp>=1.2"
    sch --help; pcb --help; sim --help

Editable (`-e`): sch finds `lib/` beside its own folder, not by an installed
name. `bin/setup-python` does the same into `.venv` here, which the `bin/`
shims run.
Optional: KiCad's `kicad-cli` on PATH (ERC, DRC, plots), `ngspice` (sim),
`rsvg-convert` (PNGs).

### On a Mac (Apple silicon)

`cloud/bootstrap.sh` is for Linux. On a Mac the same five pieces go in by
hand, from this folder, in this order:

    bin/setup-python
    bin/setup-kicad
    . vendor/kicad-install-linux/kicad-gs/env.sh
    git clone https://github.com/shieldyguy/astar-router ~/astar-router && ~/astar-router/install.sh
    git clone https://github.com/shieldyguy/cloud-parts ~/cloud-parts
    bin/parts library import ~/cloud-parts --into ~/cloud-view
    export PARTS_REPO=~/cloud-view PARTS_LIB=~/cloud-view/kicad SCH_NO_FETCH=1
    brew install ngspice librsvg

| step | what it does | it worked when |
| --- | --- | --- |
| `bin/setup-python` | makes `.venv` here with `sch`, `pcb`, `sim` and `lcsc2kicad`; the `bin/` shims run in it | `bin/sch --help` and `bin/pcb --help` print their verbs |
| `bin/setup-kicad` | clones `github.com/shieldyguy/kicad` to `~/kicad` (a small sparse clone) and runs its `install.sh` with the commit in `kicad-build`: the prebuilt macOS arm64 release, 99 MB, unpacked into `vendor/kicad-install-linux/kicad-gs` here (`KiCad Braid.app`, `kicad-cli`, `kicad-python` with kipy; the folder's name is the same on a Mac). Nothing is compiled, and no GitHub login is needed. It ends with its own check table. Its `next:` line names `vendor/kicad-install-linux/env.sh`, the Linux place; on a Mac the file is the one in the next row | `kicad-cli version` says `10.99.0` after the `env.sh` line |
| `. vendor/kicad-install-linux/kicad-gs/env.sh` | puts that KiCad first for this shell; put the line, with the full path, in `~/.zshrc` to keep it. `sch` and `pcb` find the build in that folder without it | `which kicad-cli` is under `vendor/kicad-install-linux/kicad-gs` |
| astar's `install.sh` | builds the router with cargo (about a minute; `brew install rust` gives cargo) and copies it to `~/.local/bin/astar`; without cargo it takes a release binary with `gh` | it ends with its own self-check; `pcb` finds `$ASTAR`, then `astar` on PATH, then `~/.local/bin/astar` |
| `parts library import` | builds the library the tools read, 12,066 parts, from the cloud-parts checkout | `bin/parts find opamp` lists parts |
| the `export` line | names that library to every tool; put it in `~/.zshrc` to keep it | `bin/sch build examples/NAME.txt --for kicad` draws a sheet |
| `brew install` | ngspice for `sim`, `rsvg-convert` for PNG pictures | `bin/sim --help`; a `pcb look` writes a PNG |

Stock KiCad 10 does not stand in for the Braid build: the tools drive it
through its own Python interface (kipy from this build), and a sheet it saves
is a newer file version than KiCad 10 opens. An Intel Mac has no prebuilt
release; `install.sh --source` in the KiCad clone builds it (an hour or more).

`sim` needs ngspice. `cloud/bootstrap.sh` installs apt's where apt answers, and
where it does not it unpacks the build in `vendor/ngspice/` (ngspice 42, the
version Ubuntu 24.04 carries, for Linux x86_64 and aarch64) under `$HW`, writes a
shim in `$HW/bin` and sets `NGSPICE`. An apt ngspice wins when there is one.
`cloud/build-ngspice.sh` is how those two archives were built and how to build
them again; `vendor/ngspice/LICENSE.txt` is ngspice's own licensing
statement.

`pip install ./pcb[step]` adds gmsh, and only `pcb outline ASSY.step` (a
board outline read out of a STEP assembly) wants it. It is **not** installed
by default and should not go into an image unthinkingly: gmsh is
GPL-2.0-or-later, these tools are Apache-2.0, and `pcb outline` imports gmsh
into its own process, so an image carrying both is a combined work handed on
under the GPL. Without it that one form of `pcb outline` refuses in one line
and says so; every other form (`--rect`, `--fit`, `--grow`, `--ears`,
`--holes`, `--notch`, `--slot`, `--snap`, `--chamfer`) wants nothing.
`cloud/bootstrap.sh --gmsh` (or `HW_GMSH=1`) installs it knowingly.

**Install time is the one time anything could reach the network**, and only
when the image is built: `pip`/`uv` want the Python packages above, and
`cloud/bootstrap.sh` and `bin/setup-kicad` want KiCad, astar and
the parts library on a bare Linux machine. They are image-build scripts;
nothing a design job runs ever opens a connection. `shieldyguy/cloud-datasheets` (the parts library's PDFs) is
private, so a clone of it succeeds only where someone has access; the
installer takes it from the folder it finds instead.
`shieldyguy/kicad` (the Braid build), `shieldyguy/cloud-parts` (the parts
library), `shieldyguy/astar-router` and `gitlab.com/kicad/code/kicad-python`
are the four it can clone.

### Building the image with no network

This is the ordinary way: lay each piece down as a folder first, and nothing
is fetched at all. `cloud/bootstrap.sh` takes each from a local folder:

| what | folder | what goes in it |
| --- | --- | --- |
| KiCad (the Braid build) | `$HW_KICAD_RELEASE`, default `$HW/kicad-release` | `manifest.json`, `SHA256SUMS` and the `*.tar.zst` of one release (`gh release download build-<sha12> -R shieldyguy/kicad -p manifest.json -p SHA256SUMS -p '*.tar.zst'`); a `.tar.zst` wants `zstd` |
| astar, the router | `~/astar-router`, or a checkout bootstrap finds on the machine | an `astar-router` checkout; its `install.sh` builds the binary with cargo (no crates to fetch) |
| the parts library | `$CLOUD_PARTS`, default `~/cloud-parts` | a `cloud-parts` checkout; its PDFs in `$CLOUD_DATASHEETS` (optional, 2 GB) |
| SPICE models | `$CLOUD_SPICE`, default `cloud-spice` beside the parts library, then `~/cloud-spice` | a `cloud-spice` checkout (optional); `sim` uses a part's model from it by part number |
| the Python packages | a wheelhouse | `pip download` them on a machine with PyPI, then `PIP_FIND_LINKS=DIR PIP_NO_INDEX=1` |

The simulator needs no folder: `vendor/ngspice/` is part of this one, and
bootstrap unpacks the archive for the machine's architecture.

`$HW` is where bootstrap puts everything heavy (`/opt/hw`, or `~/.hw` when
`/opt` is not writable); it says which on its first line.

With all five laid down, `bash cloud/bootstrap.sh` installs the whole
toolchain with the network off, and `cloud/bootstrap.sh --check` prints the
table of what works.

### Shells that do not read env.sh

bootstrap writes `$HW/env.sh` and has `/etc/profile.d` and `~/.bashrc`
source it, which a login or interactive shell reads and `sh -c` does not.
A shell without it still runs the tools: `bin/sch`, `bin/pcb`, `bin/sim`
and `bin/parts` find the venv on their own (`$TOOLS_VENV`, else the `.venv`
bootstrap links here), so call them by path. What such a shell lacks is
`$HW/bin` on PATH, and with it the `sips` shim the sch MCP server narrows
its pictures with; without the shim the pictures go out at full size.
`. $HW/env.sh` at the top of the command gives a shell the whole
environment.

## The parts library

The tools read parts from a library in their own layout. Build it from a
cloud-parts checkout, once:

    bin/parts library import $CLOUD_PARTS --into VIEW [--datasheets $CLOUD_DATASHEETS]
    export PARTS_REPO=VIEW PARTS_LIB=VIEW/kicad SCH_NO_FETCH=1

A part is named by its MPN. Find one by its values:

    bin/parts find mosfet "channel = 'n' and vds >= 30"     # or cloud-parts find, the same table
    bin/parts find --help                                   # every kind and its columns
    bin/parts BSS138                                        # one part: pins, ratings, datasheet

`PARTS` is the nickname the library wears inside KiCad: `PARTS.kicad_sym`,
`PARTS.pretty` and `PARTS.3dshapes` under `$PARTS_LIB`, and `PARTS:<MPN>` on
every symbol and footprint a design places. `parts library import` writes
those names and `parts library register` puts them in KiCad's own tables.

**Everything here works with no internet.** The library, the drawing, the
board and the checks all read local files only. Nothing is fetched
(`SCH_NO_FETCH=1` says so before any connection), and no verb offers to fetch:
the paths that filed a part from a catalogue are not part of this export.
A part is named by the maker's own number everywhere — in a circuit file, in
help text, in every worked example — and every number named in this export is
one cloud-parts carries, so an example can be built as it stands. No
distributor's catalogue id appears anywhere.

Paths the tools look for can be set: `TOOLS_VENV`, `PARTS_REPO` and
`TOOLS_PARTS` (the library), `PARTS_LIB` (its KiCad files), `CLOUD_PARTS`,
`CLOUD_DATASHEETS`, `CLOUD_SPICE` (the SPICE models `sim` reads),
`TOOLS_LIBRARY`,
`TOOLS_DESIGNS_ROOT` (where `parts` looks for boards, default `~/designs`).

## No tests here

Nothing in this folder is a test, a fixture or a sample design. The
suites run where this folder is built, not in it, and a failing suite
stops the release. What is here is meant to be read and used: the code,
the docs, and `examples/`.

To see the code exercised, build something: take
`examples/ldo-fixed.txt` into a design folder and run `sch build`, then
`pcb seed` on the sheet it writes.

<!-- LICENSING -->
## Licensing

- Source code (Apache-2.0, `LICENSE`): every `.py` and `.sh` file and every script in `bin/` and `cloud/`, each with an `SPDX-License-Identifier` line at its top, and the packaging files (`pyproject.toml`, `uv.lock`).
- Everything else (CC0-1.0, `LICENSE-NONCODE`): the docs (`*.md`, `sch/docs/`, `pcb/docs/`, `skills/`, `agents/`), pictures (`*.png`), the pin shapes and fab rules (`library/pins/`, `library/rules/`), samples and test fixtures.
- `vendor/kicad-footprints/**`: CC-BY-SA-4.0 WITH KiCad-libraries-exception, the KiCad library contributors.
- `vendor/ngspice/**`: BSD-3-Clause AND LGPL-2.0-or-later, the ngspice team and the Regents of the University of California.
- `sch/tests/fixtures/cloud-parts/kicad/**`: CC-BY-SA-4.0 WITH KiCad-libraries-exception, the KiCad library contributors.
- `sch/tests/fixtures/cloud-parts/**`: CC0-1.0, the cloud-parts contributors.
- `packages/lcsc2kicad/**`: Apache-2.0, 2026 Chris McDowell.
- `REUSE.toml` states the same for tools that read it; `LICENSES/` holds every text. Copyright 2026 Chris McDowell where no other holder is named.
- `NOTICE` names the few files that sit at the edge of GPL code; `THIRD-PARTY.md` lists every dependency's license.
<!-- /LICENSING -->
