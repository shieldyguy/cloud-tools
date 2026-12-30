# Pin exemplars

One circuit file per template in `sch/docs/pin-blocks.md`: a small anchor
and one rule's parts, and nothing else, so the shape can be seen without a
board around it. When `sch rules` says a part is drawn wrong, the rule it
names is drawn here.

The rule itself is the file's `plan` lines, between "pulled:" and "The
anchor". Build one the way you would build any design:

    mkdir -p work/hang/docs && cp examples/pin-shapes/hang-to-rail.txt work/hang/docs/hang.txt
    cd work && sch build hang --for kicad

| file | the rule, drawn |
| --- | --- |
| `hang-to-ground` | LP5907, a 100k pull-down on EN |
| `hang-to-rail` | LP5907, a 10k pull-up on EN to +5V |
| `bypass` | LP5907, 1 uF on IN, in its own column off U1.1 |
| `series-then-flag` | LP5907, 1k in series with EN |
| `series-then-hang` | LP5907, 10k then an LED on OUT |
| `bridge` | TMC2209, 22 nF across CPO/CPI; the other pins are open on purpose |
| `rail-to-rail` | an XH-2 in, a B5819W from VBUS to +5V |
| `connector-fan` | an XH-4: 5V, TX, RX, GND |
| `one-above-two-below` | LP5907 with a divider on OUT: one part above the node, two below |

Every part named here is in cloud-parts, so each of these builds as it
stands.
