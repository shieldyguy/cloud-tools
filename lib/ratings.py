# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A filed part's ratings: JLC's spec table, as pcbparts.dev serves it, cut
down to the few fields a schematic carries.

Not a tool; `parts ratings` and `parts get` file what `from_specs` returns
into part.json as `ratings`, beside the verbatim `specs`, and sch writes
them onto the KiCad symbol. The table below is the whole rule: a field is
the first of its JLC keys the part has, and JLC's "-" is no value.
"""

# field -> JLC spec keys, first present wins. A resistor's
# "Voltage-Supply(Max)" is its working-voltage limit, not a rating anyone
# looks up, so it stays in `specs` and out of `voltage`.
RATINGS = (
    ("voltage", ("Voltage Rating", "Voltage Rating (DC)", "Voltage Rating (Max)")),
    ("tolerance", ("Tolerance",)),
    ("tempco", ("Temperature Coefficient",)),     # X7R on a capacitor, ±100ppm/℃ on a resistor
    ("power", ("Power(Watts)", "Pd - Power Dissipation")),
    ("current", ("Current Rating",)),
)


def specs_of(reply):
    """The spec table from a pcbparts.dev jlc_get_part reply: `specs` as a
    dict, else `attributes` as a list of {name, value}. {} when neither."""
    if not isinstance(reply, dict):
        return {}
    specs = reply.get("specs")
    if isinstance(specs, dict) and specs:
        return {str(k): str(v) for k, v in specs.items()}
    attrs = reply.get("attributes")
    if isinstance(attrs, list):
        return {str(a["name"]): str(a.get("value", "")) for a in attrs
                if isinstance(a, dict) and a.get("name")}
    return {}


def from_specs(specs):
    """{field: value} for the fields of RATINGS this spec table fills."""
    out = {}
    for name, keys in RATINGS:
        for k in keys:
            v = (specs.get(k) or "").strip()
            if v and v != "-":
                out[name] = v
                break
    return out
