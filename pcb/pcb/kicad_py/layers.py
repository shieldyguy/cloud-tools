# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run: layers.py BOARD OUT COUNT        the board at COUNT copper layers, saved as OUT
                       layers.py BOARD --check          what the board carries, read back

The change is KiCad's own (SetBoardEnabledLayers on the pinned 11 build: the
inner layers added to the table, every track, via, pad and zone left where it
was); a through-hole pad not on every copper layer is put on all of them. One
JSON line on stdout: {was, through, fixed, vias, blind} for the change;
{copper, names, short_pads, short_vias, vias} for the check. The board's
thickness is the file's, which the caller writes and reads itself."""
import json
import sys

import door
from kipy.proto.board.board_types_pb2 import BoardLayer as L, PadType, ViaType

board_path = sys.argv[1]
k, b = door.open_board(board_path)


def copper(n):
    return [L.BL_F_Cu] + [L.Value(f"BL_In{i}_Cu") for i in range(1, n - 1)] + [L.BL_B_Cu]


def is_cu(l):
    return L.BL_F_Cu <= l <= L.BL_B_Cu


def ref_of(pad, fps):
    return fps.get(pad.parent.value, "?") + "." + pad.number if pad.parent else pad.number


def on_all(items, cu):
    """item -> False when a padstack misses one of the copper layers."""
    if not items:
        return {}
    pres = b.check_padstack_presence_on_layers(items, cu)
    return {it: all(pres.get(it, {}).get(l, False) for l in cu) for it in items}


fps = {f.id.value: f.reference_field.text.value for f in b.get_footprints()}
pads = b.get_pads()
vias = b.get_vias()
if sys.argv[2] == "--check":
    n = b.get_copper_layer_count()
    cu = copper(n)
    th = [p for p in pads if p.pad_type == PadType.PT_PTH]
    pad_ok = on_all(th, cu)
    via_ok = on_all(vias, cu)
    print(json.dumps({"copper": n, "names": [b.get_layer_name(l) for l in cu],
                      "short_pads": [ref_of(p, fps) for p in th if not pad_ok[p]],
                      "short_vias": sum(1 for v in vias if not via_ok[v]), "vias": len(vias)}))
    k.close()
    sys.exit(0)

out_path, n = sys.argv[2], int(sys.argv[3])
was = b.get_copper_layer_count()
if n != was:
    b.set_enabled_layers(n, [l for l in b.get_enabled_layers() if not is_cu(l)])
cu = copper(n)
th = [p for p in pads if p.pad_type == PadType.PT_PTH]
pad_ok = on_all(th, cu)
fixed = []
short = [p for p in th if not pad_ok[p]]
if short:
    for p in short:
        p.padstack.layers = sorted(set(p.padstack.layers) | set(cu))
    done = b.update_items(short)
    if len(done) != len(short):
        raise SystemExit("layers: KiCad would not put these through pads on every copper layer: "
                         + " ".join(ref_of(p, fps) for p in short))
    fixed = [ref_of(p, fps) for p in short]
blind = [round(door.mm(v.position.x), 4) for v in vias if v.type != ViaType.VT_THROUGH]
door.save(b, out_path)
k.close()
print(json.dumps({"was": was, "through": len(th), "fixed": fixed, "vias": len(vias), "blind": blind}))
