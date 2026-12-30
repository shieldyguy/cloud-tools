# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run: refill.py BOARD OUT

Every pour on BOARD filled by KiCad's own zone filler (the pinned 11 build
over the IPC API), saved as OUT."""
import sys

import door

k, b = door.open_board(sys.argv[1])
b.refill_zones()
door.save(b, sys.argv[2])
k.close()
