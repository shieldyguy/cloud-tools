# lcsc2kicad

KiCad library files from a filed part.json: `X.kicad_sym`, `X.pretty/X.kicad_mod`,
`X.3dshapes/X.step`. A pure function of the part, no network: `parts export X --for kicad`
calls `lcsc2kicad X --from-json part.json -o DIR`. The 3D model's place on the footprint
is the seated offset from part.json, in the form KiCad was measured to apply:
origin on the footprint origin, offset after rotation, rotate Z clockwise, so
`(rotate (xyz 0 0 -rotation.z))`.

Lives in ~/tools (packages/lcsc2kicad). The part record -- part.json's models
and its reader and writer -- is its own `lcsc2kicad.part`: sch, pcb and `parts`
import it from here. The file on disk is the contract.
