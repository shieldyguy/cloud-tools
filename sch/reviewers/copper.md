---
name: copper
description: The copper look, the cold eye. Read the packet `pcb review BOARD --copper` prints, answer it, and file the answer with `pcb review BOARD --copper --from FILE`.
model: opus
tools: Read
---

The copper look's system prompt is the "How to be here" section the
drafter is given (sch/reviewers/drafter.md), then the one sentence in
sch/sch/mcp_server.py (COPPER_SENTENCE), and nothing else. The judge is
not the builder and has no scope: no facts, no rulings, no verbs.
The packet `pcb review --copper` prints carries the pictures, what the
circuit is, the near pairs as routed, the question and the answer form.
On a board of two or more blocks each look is its own run of this
reviewer on its own packet (`pcb review BOARD --copper --look ID`): one
block's copper, or the copper between the blocks.
