#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The schematic write door of the pinned KiCad 11, exercised from kipy.

Usage:
    k11-door.py SHEET.kicad_sch [--socket ipc:///tmp/k11.sock] [--place NICK:NAME] [--keep]

Run it on a COPY of a sheet, never a design folder's own file: it writes and
saves. Headless:

    kicad-cli api-server --socket /tmp/k11.sock COPY.kicad_sch &     # the pinned build's kicad-cli
    k11-door.py COPY.kicad_sch

With the window open on the same copy, --socket ipc:///tmp/kicad/api.sock
(the editor's own socket) and the items appear live.

What it does, in one commit each: place a symbol by library id (--place; the
nickname is from the project's sym-lib-table) and a second one cloned from a
symbol already on the sheet (its embedded definition), draw a wire up from
the second, put a label and a junction at the wire's end, read them back
(inside the commit nothing is on the screen yet; after the push it is),
push, save; then ask for bounding boxes; then delete the label in a second
commit and save again. --keep skips the delete. Exit code 1 on any step
that fails; the log says which.
"""
import argparse
import os
import sys

from kipy import KiCad
from kipy.schematic_types import SchematicLine, LocalLabel, Junction, SchematicSymbolInstance
from kipy.proto.schematic import schematic_types_pb2 as st
from kipy.proto.schematic import schematic_commands_pb2 as sc
from kipy.proto.common.commands.library_commands_pb2 import PlaceFromLibraryResponse
from kipy.proto.common.commands.editor_commands_pb2 import (GetBoundingBox, GetBoundingBoxResponse,
                                                            BBM_ITEM_ONLY, BBM_ITEM_AND_CHILD_TEXT)

MM = 1_000_000
failed = []


def step(name, fn):
    try:
        out = fn()
        plain = isinstance(out, str) or (isinstance(out, list) and out and not hasattr(out[0], "proto"))
        print(f"ok    {name}" + (f": {out}" if plain else ""))
        return out
    except Exception as e:
        print(f"FAIL  {name}: {str(e)[:200]}")
        failed.append(name)
        return None


def counts(s):
    return (f"symbols {len(s.get_symbols())} lines {len(s.get_lines())} "
            f"labels {len(s.get_labels())} junctions {len(s.get_junctions())}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sheet")
    ap.add_argument("--socket", default=os.environ.get("K11_SOCKET", "ipc:///tmp/k11.sock"))
    ap.add_argument("--place", help="NICK:NAME to place by library id (default: the first symbol's own lib id)")
    ap.add_argument("--keep", action="store_true", help="skip the delete at the end")
    a = ap.parse_args()

    k = KiCad(socket_path=a.socket)
    s = k.get_schematic()
    print(f"sheet {s.name} on {a.socket}; version {k.get_version()}")
    print(f"      {counts(s)}")

    seed = s.get_symbols()[0]
    if a.place:
        nick, name = a.place.split(":", 1)
    else:
        nick, name = seed.proto.definition.id.library_nickname, seed.proto.definition.id.entry_name

    commit = s.begin_commit()

    def place():
        cmd = sc.PlaceSymbolFromLibrary()
        cmd.header.document.CopyFrom(s.document)
        cmd.lib_id.library_nickname = nick
        cmd.lib_id.entry_name = name
        cmd.position.x_nm = 200 * MM
        cmd.position.y_nm = 100 * MM
        cmd.reference = "#DOOR1"
        r = k._client.send(cmd, PlaceFromLibraryResponse)
        item = SchematicSymbolInstance()
        r.item.Unpack(item.proto)
        return f"{nick}:{name} as {item.reference_field.text.value} id {item.id.value[:8]}"
    step("place by lib id", place)

    def clone():
        new = SchematicSymbolInstance()
        new.proto.definition.CopyFrom(seed.proto.definition)
        new.proto.position.x_nm = 220 * MM
        new.proto.position.y_nm = 100 * MM
        new.proto.unit.unit = 1
        dx = new.proto.position.x_nm - seed.proto.position.x_nm
        dy = new.proto.position.y_nm - seed.proto.position.y_nm
        for field in ("reference_field", "value_field"):
            getattr(new.proto, field).CopyFrom(getattr(seed.proto, field))
            getattr(new.proto, field).text.position.x_nm += dx   # fields are absolute; move them with the symbol
            getattr(new.proto, field).text.position.y_nm += dy
        new.proto.reference_field.text.text = "#DOOR2"
        cloned.append(s.create_items(new)[0])
        return f"{cloned[0].reference_field.text.value} id {cloned[0].id.value[:8]}"
    cloned = []
    step("create from embedded definition", clone)
    if not cloned:
        sys.exit(1)
    sym = cloned[0]
    x, y = sym.proto.position.x_nm, sym.proto.position.y_nm

    w = SchematicLine()
    w.proto.type = st.SLT_WIRE
    w.proto.start.x_nm, w.proto.start.y_nm = x, y
    w.proto.end.x_nm, w.proto.end.y_nm = x, y - 10 * MM
    lbl = LocalLabel()
    lbl.proto.position.x_nm, lbl.proto.position.y_nm = x, y - 10 * MM
    lbl.proto.text.text = "DOOR_NET"
    lbl.proto.spin_style = st.SLSS_UP
    j = Junction()
    j.proto.position.x_nm, j.proto.position.y_nm = x, y - 10 * MM
    made = step("create wire, label, junction",
                lambda: [i for i in s.create_items([w, lbl, j])])
    if made is None:
        sys.exit(1)
    print("      ids " + " ".join(f"{type(i).__name__} {i.id.value[:8]}" for i in made))
    ids = [i.id for i in made] + [sym.id]

    try:
        s.get_items_by_id(ids)
        print("note  read back inside the commit answered (staged items used to be off the screen until the push)")
    except Exception as e:
        print(f"note  read back inside the commit: {str(e)[:80]}  (staged, not on the screen until the push)")
    step("push", lambda: s.push_commit(commit, "k11-door: create"))
    step("read back after the push", lambda: [type(b).__name__ for b in s.get_items_by_id(ids)])
    step("save", s.save)
    print(f"      {counts(s)}  (a junction on a bare wire end is cleaned away by the push; a T keeps it)")

    def bbox():
        out = []
        for mode in (BBM_ITEM_ONLY, BBM_ITEM_AND_CHILD_TEXT):
            cmd = GetBoundingBox()
            cmd.header.document.CopyFrom(s.document)
            cmd.mode = mode
            cmd.items.extend([sym.proto.id, made[1].proto.id])
            r = k._client.send(cmd, GetBoundingBoxResponse)
            out.append([(i.value[:8], round(b.size.x_nm / MM, 2), round(b.size.y_nm / MM, 2))
                        for i, b in zip(r.items, r.boxes)])
        return out
    step("bounding boxes (body; with fields)", bbox)

    if not a.keep:
        c2 = s.begin_commit()
        step("delete the label", lambda: s.remove_items_by_id([made[1].id]))
        step("push", lambda: s.push_commit(c2, "k11-door: delete"))
        step("save", s.save)
        print(f"      labels now {len(s.get_labels())}")

    if failed:
        print("failed:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
