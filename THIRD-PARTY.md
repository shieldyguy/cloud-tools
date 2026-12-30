# Third-party software

What these tools use and under which license. Everything below is installed
separately (pip, a package manager, or its own checkout) except the two things
this folder carries: KiCad's five footprints in `vendor/kicad-footprints/` and
the ngspice build in `vendor/ngspice/`, each described below. "In-process" means
Python imports it into the tools' own process; "subprocess" means the tools run
it as a separate program.

## Python packages

| Package | License | How it is used | Needed for |
|---|---|---|---|
| openpyxl | MIT | in-process | sch: the BOM spreadsheet (a dependency of sch) |
| mcp (Model Context Protocol SDK) | MIT | in-process | sch's MCP server (`mcp` extra) |
| numpy | BSD-3-Clause | in-process | pcb heat, current, legaliser (`heat` extra) |
| scipy | BSD-3-Clause | in-process | pcb heat and current solvers (`heat` extra) |
| gmsh | GPL-2.0-or-later (with exceptions) | in-process, optional | pcb outline from STEP (`step` extra); see NOTICE |
| pydantic | MIT | in-process | the part record (`packages/lcsc2kicad`) |
| click | BSD-3-Clause | in-process | `lcsc2kicad`'s command line |
| pytest | MIT | in-process | the tests |
| kicad-python (kipy) | MIT | in-process, in KiCad's plugin Python or a separate venv | pcb/pcb/kicad_py, kicad-plugin, sch/tools/k11-door.py |
| protobuf (google.protobuf, via kipy) | BSD-3-Clause | in-process | kicad-plugin |
| jsonschema | MIT | in-process, optional | kicad-plugin/test.sh |
| click, colorama, iniconfig, packaging, pluggy, pygments, exceptiongroup, tomli (pcb/uv.lock) | BSD-3-Clause / BSD / MIT / Apache-2.0 or BSD-2-Clause | transitive | pcb's locked environment |

## Packages in this folder under their own license

| Package | License | Used by |
|---|---|---|
| `packages/lcsc2kicad` (depends on click, pydantic) | Apache-2.0, as its `pyproject.toml` and its own `LICENSE` state | sch, pcb, `parts`: the part record, the KiCad S-expression reader/writer `lcsc2kicad.sx`, the symbol writer |

## Pictures made here

`kicad-plugin/icons/*.png` are six 24 x 24 RGBA PNGs drawn in this repository
for the KiCad toolbar buttons: a plus, a down arrow and a ring, each one flat
colour (`#282828`, and `#e1e1e1` for the dark theme) on transparency, with no
anti-aliasing and no metadata chunks. They are not from any third-party icon
set and carry no third-party licence; they are under this collection's
non-code licence like the rest of the pictures here.

## KiCad library files

| Path | License |
|---|---|
| `vendor/kicad-footprints/` (five footprints: a fiducial, mounting holes) | CC-BY-SA-4.0 WITH KiCad-libraries-exception, the KiCad library contributors (`NOTICE.txt` there) |
| `sch/tests/fixtures/cloud-parts/kicad/` (the symbols and footprints of eight test parts) | the same |

## Test data from cloud-parts

`sch/tests/fixtures/cloud-parts/` (`selection.csv`, `table/`): eight rows of
cloud-parts' parameter table, CC0-1.0 from the cloud-parts contributors. Its
`quote` fields are short excerpts from the makers' datasheets and remain
their copyright. `REUSE.toml` states each path's license.

## Programs run as separate processes

| Program | License | Used by |
|---|---|---|
| KiCad (kicad-cli, and its Python with `pcbnew`) | GPL-3.0-or-later | sch/pcb: ERC, DRC, netlists, plots, fills; the pcbnew fallback scripts (see NOTICE) |
| ngspice | BSD-3-Clause AND LGPL-2.0-or-later (its own `COPYING`, kept here as `vendor/ngspice/LICENSE.txt`) | sim; a build of it is in this folder, below |
| rsvg-convert (librsvg) | LGPL-2.1-or-later | PNG and PDF renders, optional |
| git, uv, node | GPL-2.0 / Apache-2.0 or MIT / MIT | setup and tests |

## The ngspice build in this folder

`vendor/ngspice/ngspice-42-linux-x86_64.tar.gz` and
`vendor/ngspice/ngspice-42-linux-aarch64.tar.gz` are ngspice 42 compiled for
Linux, so that a machine which can reach nothing but this folder can still
simulate. `cloud/bootstrap.sh` unpacks the one for its architecture only when
apt has no ngspice of its own.

- **Version and source.** ngspice 42, the version Ubuntu 24.04 carries, from the
  project's release tarball `ngspice-42.tar.gz`
  (`https://downloads.sourceforge.net/ngspice/ngspice-42.tar.gz`, SHA-256
  `737fe3846ab2333a250dfadf1ed6ebe1860af1d8a5ff5e7803c772cc4256e50a`).
- **How it was built.** `cloud/build-ngspice.sh`, in `ubuntu:24.04`, pinning that
  checksum: `./configure --prefix=/ngspice --without-x --with-readline=no
  --disable-debug CFLAGS="-O2" LDFLAGS="-static-libgcc -static-libstdc++"`. No X,
  no readline, no OpenMP, no XSPICE. The archive holds `bin/ngspice` and
  `share/ngspice` and nothing else.
- **License.** `BSD-3-Clause AND LGPL-2.0-or-later`: ngspice is under the Modified
  BSD license except for the parts its `COPYING` lists, of which this build
  contains `src/frontend/numparam` (LGPL v2 or newer). `COPYING` ships beside the
  archives as `LICENSE.txt`, and both license texts are in `LICENSES/`. The
  corresponding source is the tarball named above; the build script reproduces
  this binary from it.

## Reference material

Datasheets, the ST reference manual, vendor SPICE models and module drawings
are third-party, copyright their owners, and are not in this folder:
`reference/manifest.csv` lists them and `reference/fetch-reference.sh` fetches
them. The LCSC/EasyEDA part data is the separate parts layer
(`reference/README.md`).

## Data

- `sim/sim/models.py` carries generic SPICE parameters (textbook diode,
  2N3904/2N3906-class transistors, a level-1 MOSFET, a behavioural op amp):
  public-domain-style textbook values, no vendor model files.
- No EasyEDA/LCSC symbols, footprints, 3D models or part records, no
  datasheets and no vendor SPICE models are included. The tests that need the
  frozen parts library are left out (README.md says which). The parts the
  tools use come from cloud-parts, built into a library by `parts library import`.
