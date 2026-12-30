# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""lcsc2kicad NAME --from-json PART.json -o DIR | --into LIBDIR — KiCad library files from a filed part

    lcsc2kicad NE556DR --from-json ~/tools/parts/NE556DR/part.json -o ~/tools/parts/NE556DR/export/kicad
    lcsc2kicad NE556DR --from-json ~/tools/parts/NE556DR/part.json --into $PARTS_LIB

-o writes NAME.kicad_sym, NAME.pretty/<footprint>.kicad_mod and
NAME.3dshapes/<model>.step, one part alone. --into adds the part to the
library at LIBDIR (PARTS.kicad_sym, PARTS.pretty, PARTS.3dshapes; --lib renames
it) and leaves what is already there: a symbol or footprint of the same
name is kept unless --refresh. The footprint names its STEP through
--model-root, ${PARTS_LIB} by default (`parts library register` sets it in
KiCad). Nothing is fetched; `parts get` files the part first. Every
guess the writer took is printed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import click

from .part import ComponentData

from .writers.kicad import LIB, LIB_VAR, add_to_library, write_part


@click.command(help=__doc__)
@click.argument("name")
@click.option("--from-json", "json_in", type=click.Path(exists=True, dir_okay=False), required=True,
              help="the part.json (lcsc2kicad.part.ComponentData) to write from")
@click.option("-o", "--output-dir", type=click.Path(file_okay=False), default=None, help="where the part's own files go")
@click.option("--into", "lib_dir", type=click.Path(file_okay=False), default=None, help="add the part to the library in this folder")
@click.option("--lib", default=LIB, show_default=True, help="the library's nickname (--into)")
@click.option("--model-root", default="${" + LIB_VAR + "}", show_default=True, help="what the footprint's model path starts with (--into)")
@click.option("--refresh", is_flag=True, help="rewrite a symbol or footprint already in the library (--into)")
def main(name: str, json_in: str, output_dir: str | None, lib_dir: str | None, lib: str, model_root: str, refresh: bool) -> None:
    comp = ComponentData.model_validate_json(Path(json_in).read_text(encoding="utf-8"))
    if lib_dir:
        # Value is what the part is, not what it is called: a symbol placed
        # by hand out of the library has to arrive saying 100kΩ, and a sheet
        # whose values are part numbers is the thing sch refuses to build a
        # BOM from. symbol_node falls back to the MPN for a part with no
        # value of its own, which is right for an IC.
        r = add_to_library(comp, Path(lib_dir), lib, model_root, kind="passive" if len(comp.symbol.pins) == 2 else "ic",
                           value=comp.value or "", refresh=refresh)
        click.echo(f"{name}: symbol {r['symbol']}, footprint {r['footprint']}, model {r['model']}  ({lib_dir})")
        for g in r["notes"]:
            click.echo(f"guess: {g}", err=True)
        sys.exit(0)
    made = write_part(comp, Path(output_dir or "."))
    for k in ("symbol", "footprint", "model"):
        if made[k]:
            click.echo(f"{k}: {made[k]}")
    for g in made["guesses"]:
        click.echo(f"guess: {g}", err=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
