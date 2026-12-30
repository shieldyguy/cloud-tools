# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""KiCad's s-expressions, read and written. A node is a list whose atoms
are tokens (str), quoted strings (Str), numbers, or booleans (yes/no).
`parse` reads a file into such lists; `dump` lays a tree out the way
KiCad does, one child per line, tab-indented, which is cosmetic: KiCad
reads any whitespace. `find`, `get` and `floats` walk a tree. Stdlib
only, so pcb (which is stdlib only) can use it too."""
from __future__ import annotations

import re


class Str(str):
    """A quoted string, as opposed to a bare token."""


def num(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def atom(a) -> str:
    if isinstance(a, Str):
        return '"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(a, bool):
        return "yes" if a else "no"
    if isinstance(a, float):
        return num(a)
    return str(a)


def dump(n, ind: int = 0) -> str:
    out: list[str] = []
    _dump(n, ind, out)
    return "".join(out)


def _dump(n, ind: int, out: list) -> None:
    """dump's pieces onto out, one pass a node: pcb cleanup writes a 2 MB board a hundred
    times a run, and the joins of joins were a fifth of its time."""
    if not isinstance(n, list):
        out.append(atom(n))
        return
    head, kids = [], []
    for c in n:
        (kids if isinstance(c, list) else head).append(c)
    words = " ".join([c if type(c) is str else atom(c) for c in head])
    if not kids:
        out.append("(" + words + ")")
        return
    out.append("(" + words)
    t = "\n" + "\t" * (ind + 1)
    for k in kids:
        out.append(t)
        _dump(k, ind + 1, out)
    out.append("\n" + "\t" * ind + ")")


_TOK = re.compile(r'[()]|"(?:[^"\\]|\\.)*"|[^\s()"]+', re.S)


def parse(text: str) -> list:
    """The trees of text. The tokens come as plain strings from one findall, no match object each: a
    15 MB board is ten million tokens, 2.0 s through finditer and its groups, 1.2 s this way."""
    stack: list[list] = [[]]
    top = stack[0]
    push, pop = stack.append, stack.pop
    for t in _TOK.findall(text):
        if t == "(":
            top = []
            push(top)
        elif t == ")":
            node = pop()
            top = stack[-1]
            top.append(node)
        elif t[0] == '"':
            top.append(Str(t[1:-1].replace('\\"', '"').replace("\\\\", "\\")))
        else:
            top.append(t)
    return stack[0]


def find(node, head: str, child: str | None = None, out: list | None = None) -> list:
    """Every list under `node` whose first token is `head` (and that has
    a child list headed `child`, when given), depth first."""
    out = [] if out is None else out
    if isinstance(node, list):
        if node and node[0] == head and (child is None or any(isinstance(c, list) and c and c[0] == child for c in node)):
            out.append(node)
        for c in node:
            find(c, head, child, out)
    return out


def get(node: list, head: str) -> list | None:
    """The first child list headed `head`, or None."""
    for c in node:
        if isinstance(c, list) and c and c[0] == head:
            return c
    return None


def floats(node: list, head: str, n: int = 2, default=None) -> tuple | None:
    """The numbers of child `head`, exactly n of them: (at x y [a]) -> (x, y, a)."""
    c = get(node, head)
    if c is None:
        return default
    vals = []
    for a in c[1:]:
        try:
            vals.append(float(a))
        except (TypeError, ValueError):
            break
    while len(vals) < n:
        vals.append(0.0)
    return tuple(vals[:n])
