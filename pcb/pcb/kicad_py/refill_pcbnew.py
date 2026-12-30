# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run when kipy is absent: refill_pcbnew.py BOARD OUT

refill.py on KiCad 10's own Python: every pour on BOARD filled by pcbnew's
ZONE_FILLER, saved as OUT (the cloud workspace)."""
import sys

import pcbnew

b = pcbnew.LoadBoard(sys.argv[1])
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(sys.argv[2], b)
