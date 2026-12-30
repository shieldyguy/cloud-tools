# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch — draw a schematic from a circuit file.

Pipeline: circuit file -> symbols from the parts library -> place -> route -> write
.kicad_sch -> render .svg -> check. Everything is in millimetres, Y up;
symbol units are converted at the edge.
"""
