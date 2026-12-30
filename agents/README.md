Agent briefs. The Agent tool's `subagent_type` is a file's `name:` here.

    reviewer.md   an adversarial review of one design: the sheets, the board, the
                  parts and the makers' documents, read-only, ending in a verdict
    router.md     a placed board to graded copper by pcb/docs/routing.md

Each is launched with the design folder or the board and what that board
carries; the brief itself says what it reads and what it hands back.

An agent runs its commands in the foreground: a background job ends its
turn and it comes back unfinished. `sch status DESIGN` and the folder's
newest files (`find DESIGN -mmin -15`) say where a run got to.
