# pcb live, pcb pull --live

The board file is the source of truth; the open KiCad 11 window is a view
with a door (the pin's IPC API). `pcb live BOARD` makes the window match the
file; `pcb pull --live BOARD` says what the window holds that the file does
not, and `--write` takes it in.

## How it compares

Both sides are read as s-expressions: the file as it is, the window by
KiCad's own SaveDocumentToString. Each top-level item is described the same
way on both sides (nanometres, degrees, names), so they compare field by
field. A field one side leaves out is KiCad's default and is not compared.
Items pair on uuid (a footprint on its reference), then on content (the same
item under another uuid counts as the same).

## What each kind maps to

| file | kind | API object | fields carried |
|---|---|---|---|
| footprint | footprint | FootprintInstance | position, rotation, side (a side change is KiCad's FlipItems, in the commit) |
| segment | track | Track | start, end, width, layer, net, locked |
| arc | arc | Arc | start, mid, end, width, layer, net, locked |
| via | via | Via | position, size, drill, layer pair, type (through, blind, buried, micro), net, locked, free |
| zone | zone | Zone (copper or rule area) | outline and holes (arcs too), net, layers, name, priority, border hatch, pad connection, clearance, min width, thermal gap and spoke width, island mode and area, solid or hatched fill and its settings, corner smoothing; rule area keepouts and placement |
| gr_line, gr_arc, gr_circle, gr_rect, gr_poly, gr_curve | shape | BoardGraphicShape | geometry, layer (Edge.Cuts is the outline), stroke width and type, fill, net, locked |
| gr_text | text | BoardText | text, position, layer, size, thickness, face, bold, italic, justification, mirror, hidden, knockout, locked |
| gr_text_box | textbox | BoardTextBox | text, corners, margins, border on/off, the text's attributes, knockout, locked |
| dimension | dimension | Dimension (aligned, orthogonal, radial, leader, center) | points, height, layer, prefix, suffix, units, format, precision, override text, line and arrow sizes, text position mode, keep aligned |
| group | group | Group | name, members (footprints by reference), locked |

An update starts from the window's own item, so what this door does not carry
stays as the window has it. A create starts from KiCad's defaults.

## What the API cannot carry

Each is said in the verb's output (`cannot:` for an item, `not carried:` for
a field), never skipped silently.

- A board text at an angle. The pin's PCB_TEXT::Deserialize sets the angle
  through EDA_TEXT::SetAttributes and leaves m_libTextAngle at 0, and
  GetTextAngle (the drawing, the writer) reads m_libTextAngle: any create or
  update lands the text at 0 degrees. Such a text is named and not sent;
  turn it in the window. A KiCad fix is one line (SetTextAngle after
  EDA_TEXT::Deserialize).
- A footprint the window lacks. ParseAndCreateItemsFromString, which would
  take the file's own footprint, is a stub in the pin (it returns an empty
  response). PlaceFootprintFromLibrary places the project library's copy by
  the file's lib id, then the reference, value and pad nets are set from the
  file. Headless (`kicad-cli api-server`) it finds no library
  (PROJECT_PCB::FootprintLibAdapter is the session's project, which the
  headless server does not load), so it is refused by name there. In a
  window it is untested.
- A footprint's contents (pads, fields and their positions, its graphics, 3D
  models): a footprint is its pose here. A footprint the file swapped for
  another (a different lib id under the same reference) is named on a
  cannot: line; its pose still goes; Update Footprint from Library or File >
  Revert in the window brings the new one.
- A zone's lock: ZONE::Deserialize does not read Zone.locked.
- A text box's border width and style: TextBox has border_enabled and
  margins, no stroke.
- A via's padstack beyond one size on every layer, and its tenting,
  covering, plugging, capping and filling.
- A zone's fill: KiCad's. The zones are refilled after the commit.
- A dimension's text: KiCad computes it.
- Board setup (stackup, design rules, netclasses, title block, page),
  embedded files and fonts. GetBoardStackup has no setter; the design rules,
  title block and embedded files have setters that this verb does not use.

## The undo story

The push is one commit named `pcb live`: one Edit > Undo in the window takes
it all back. The refill after it is KiCad's own step. The file is not written
by `pcb live` (unless `--save`, which has KiCad write it in the 11 format; the
file before is kept, `pcb back`). `pcb pull --live --write` keeps the file
before at build/pcb/live/NAME.before-pull.kicad_pcb and prints the cp that
puts it back.

## Two writers

After every push, and after a pull --write, the window as it stands is kept
at build/pcb/live/NAME.synced.kicad_pcb. The next push reads the window
against it. An item the window changed, added or deleted since, which the
file does not have, is an edit made in the window: the push stops and lists
them. `--take-window` writes those into the file first and pushes the rest.
`--force` overwrites them. A window KiCad calls saved holds no edit. A window
with unsaved changes and no record counts every difference as an edit.

`pull --live --write` takes only the window's edits by the same reading. A
difference that came from the file is left for `pcb live` to push, and an
item the window never had (one the API could not send) stays in the file.

## The writer

`--write` replaces a differing node with the window's node, adds one only
the window has, takes out one only the file has, and moves footprints by
`pcb put`. The file's own version line is kept. The window's node forms for
these kinds open in 10.0.6.
