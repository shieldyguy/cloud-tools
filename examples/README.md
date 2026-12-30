# Worked circuit files

A circuit file is the source of truth for a design: plain text, one statement
per line, and everything `sch` draws and `pcb` seeds comes out of it. The
format is `sch help-format`; these are the format written out.

Every part named here is named by the maker's own number, and every one of
them is in cloud-parts, so each of these builds as it stands.

## Running one

A design is a folder. Put the file in it as `docs/NAME.txt`:

    mkdir -p work/ldo/docs && cp examples/ldo-fixed.txt work/ldo/docs/ldo.txt
    cd work && sch status ldo          # what kind of design this is, and the next command
    sch build ldo --for kicad          # draws ldo/kicad/ldo.kicad_sch
    pcb seed ldo/kicad/ldo.kicad_sch   # the board from that sheet

The first build ends `NOT DONE`: a tile nobody has looked at is not signed.
`sch review ldo` prints the packet for the look; `sch rules ldo` is the
checker on its own.

## The eight

| file | what it is for |
| --- | --- |
| `ldo-fixed.txt` | a fixed LDO between two ceramics, with its enable pull-up: the plainest power block, and the one most sheets lean on |
| `buck-ap63203.txt` | a switcher: a hot loop, a switch node, a feedback divider, and the `near` and `tap` lines that tell the placer which parts must stay together |
| `opamp-inverting.txt` | an analog stage: a summing node on a fine-pitch chip, feedback around it |
| `mcu-attiny85.txt` | a through-hole MCU with its decoupling: the smallest complete digital block |
| `mcu-atmega328-xtal.txt` | the same with a crystal and its load caps, and more pins than fit on one side |
| `i2c-eeprom.txt` | a bus: address pins strapped, two pull-ups to the rail, one decoupler |
| `usb-c-input.txt` | a connector block: USB-C in, CC resistors, an ESD array |
| `led-indicator.txt` | the smallest file here: two parts and a net. Read this one first |

## `pin-shapes/`

One file per drawing rule in `sch/docs/pin-blocks.md`: the rule alone on a
small anchor, so the shape can be seen without a board around it. When
`sch rules` says a part is drawn wrong, the rule it names is drawn here.
