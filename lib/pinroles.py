#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What an MCU net needs from its pin, and whether a pin's signals give it --
shared by netlist-check and sch pins.

Not a tool; nothing here prints. Import it the way netlist-check does:

    import os, sys
    sys.path.insert(0, os.path.expanduser("~/tools/lib"))
    from pinroles import expected_role, role_pattern, pin_can, parse_needs

Three sources, three confidences, and the caller prints which one answered:

  needs     the circuit file says so: `needs TIM3_CH OUT1_EN OUT2_EN`. The
            designer's own statement, checked against the chip's table.
            `needs out GPIO DIR ENN` adds that the MCU only drives them.
  declared  the net's name is a signal: USART2_TX.
  guessed   a fragment of the name matched a hunch about naming (TEMP -> ADC).
            Opinion, stated so any single row can be disagreed with.
"""

import importlib.util
import os
import re

# A role is one of these classes, a channel family (TIM3_CH: any channel of
# TIM3), or one exact signal (USART2_TX).
CLASSES = {
    "ADC":   re.compile(r"ADC\d+_IN[PN]?\d+"),
    # a timer channel, not its complement: TIM15_CH1N is an inverted twin of
    # CH1, only on when CH1 is, so STEP on PB13 would have been no STEP
    "timer": re.compile(r"TIM\d+_CH\d+(?!\d|N)"),
    "UART":  re.compile(r"US?ART\d+_(TX|RX)"),
    "I2C":   re.compile(r"I2C\d+_(SCL|SDA)"),
    "SPI":   re.compile(r"SPI\d+_(SCK|MISO|MOSI)"),
    "CAN":   re.compile(r"CAN\d*_(TX|RX)"),
}

# Roles that want only an I/O pin. EXTI adds, across the nets that need it,
# that no two share a line number: PB3 and PC3 are both EXTI3.
ANY_IO = ("GPIO", "EXTI")

# Net-name fragment -> (what it needs, how to recognise it in a signal list)
EXPECT = [
    ("ADC",   re.compile(r"VSENSE|ISENSE|_SENSE|SENSE_|TEMP|VMON|IMON|"
                         r"_AIN\b|(?:\b|_)ADC|FEEDBACK|_FB\b"),
              CLASSES["ADC"]),
    ("timer", re.compile(r"PWM|_CH\d\b"),          CLASSES["timer"]),
    ("UART",  re.compile(r"U(S)?ART\d*_?(TX|RX)"), CLASSES["UART"]),
    ("I2C",   re.compile(r"\b(SCL|SDA)\b|\bI2C"),  CLASSES["I2C"]),
    ("SPI",   re.compile(r"\b(SCK|MISO|MOSI)\b|\bSPI\d"),
              CLASSES["SPI"]),
    ("CAN",   re.compile(r"\bCAN\d*_"),            CLASSES["CAN"]),
]

# A net named USART2_TX must land on a pin with USART2_TX -- not merely
# "some UART". Peripheral instance is where the real conflicts hide.
EXACT = re.compile(r"((?:LP)?US?ART\d+_(?:TX|RX|CK|CTS|RTS|DE)"
                   r"|TIM\d+_CH\d+N?"
                   r"|I2C\d+_(?:SCL|SDA)"
                   r"|SPI\d+_(?:SCK|MISO|MOSI|NSS)"
                   r"|(?:FD)?CAN\d*_(?:TX|RX)"
                   r"|ADC\d+_IN[PN]?\d+)")


def _is_power(upper):
    """lib/netlist.py's POWER test, loaded from beside this file however the caller imported us."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "netlist.py")
    spec = importlib.util.spec_from_file_location("pinroles_netlist", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    global _is_power
    _is_power = lambda u: bool(mod.POWER.match(u))
    return _is_power(upper)


def role_pattern(role):
    """The signal-name pattern a role accepts; None for a role any I/O pin gives."""
    if role in CLASSES:
        return CLASSES[role]
    if role in ANY_IO:
        return None
    if re.fullmatch(r"[A-Z0-9]+_CH", role):
        return re.compile(r"^%s\d+$" % re.escape(role))
    return re.compile(r"^%s$" % re.escape(role))


def expected_role(net_name, needs=None):
    """(what the net needs, how to spot it in a signal list, why we think so);
    (None, None, None) when nothing says. `needs` is parse_needs() of the
    circuit file, and it wins over the name."""
    if needs and net_name in needs:
        role = needs[net_name]
        return role, role_pattern(role), "needs %s" % role
    upper = net_name.upper()
    if _is_power(upper):
        return None, None, None
    exact = EXACT.search(upper)
    if exact:
        signal = exact.group(1)
        return signal, re.compile(r"^%s$" % re.escape(signal)), "declared"
    for role, name_re, sig_re in EXPECT:
        hit = name_re.search(upper)
        if hit:
            return role, sig_re, "guessed from %r" % hit.group(0)
    return None, None, None


def pin_can(pattern, kind, signals):
    """(does the pin give the role, the signal that does it). A pattern of None
    is a role any I/O pin gives."""
    if pattern is None:
        return kind in ("I/O", "MonoIO"), "GPIO" if kind in ("I/O", "MonoIO") else ""
    hit = next((s for s in signals if pattern.search(s)), "")
    return bool(hit), hit


def _needs_lines(text):
    """(is it `needs out`, role, nets) for each `needs` line of a circuit file."""
    for raw in text.splitlines():
        words = raw.split("#", 1)[0].split()
        if not words or words[0].lower() != "needs":
            continue
        out = len(words) >= 4 and words[1].lower() == "out"
        if out:
            words = words[1:]
        if len(words) >= 3:
            yield out, words[1], words[2:]


def parse_needs(text):
    """A circuit file's `needs [out] ROLE NET [NET ...]` lines -> {net: role}."""
    return {net: role for _out, role, nets in _needs_lines(text) for net in nets}


def parse_outputs(text):
    """The nets a `needs out ROLE NET ...` line names: the designer's word that
    the MCU drives them, which a pin pulled down at reset can carry."""
    return {net for out, _role, nets in _needs_lines(text) if out for net in nets}


def drives(net_name, role, outputs=()):
    """Does the MCU only drive this net? `needs out` says so, and a transmit
    signal (USART2_TX) is one by name. Anything else may be read -- a timer
    role is input capture or PWM, GPIO either way -- and counts as an input."""
    return net_name in outputs or bool(role and re.search(r"_TX$", role))


def exti_line(pin_name):
    """PB13 -> 13; None for a pin that is not a port pin."""
    m = re.match(r"P[A-K](\d+)", pin_name.strip())
    return int(m.group(1)) if m else None


def dead_battery(listed):
    """The UCPD instance whose dead-battery pull-down sits on this package
    position ("UCPD2"), else "". On the G0B1 a pin that lists a UCPDn_CCm
    signal carries Rd, about 5 k to ground, from reset until firmware sets
    SYSCFG UCPDn_STROBE, so an input there reads low at boot (HALL2_IN on
    PD2). Every part whose table lists a CC signal is treated the same,
    which errs toward refusing a pin. ST's UCPDn_DBCCm signal sits on the
    other pin of each pair (PA9, PA10, PD1, PD3 on the G0B1), not the pulled
    one."""
    for _name, _kind, signals in listed or []:
        for s in signals:
            m = re.match(r"(UCPD\d+)_CC\d+$", s)
            if m:
                return m.group(1)
    return ""


def timer_instance(signal):
    """TIM15_CH2 -> TIM15, LPTIM1_CH1 -> LPTIM1; "" for anything else."""
    m = re.match(r"([A-Z]*TIM\d+)_CH\d+", signal or "")
    return m.group(1) if m else ""


def timer_clashes(taken):
    """Timer instances two nets use against the rule, {TIMx: [nets]}. `taken`
    is (net, role, signal) for each net's pin. A net with a timer signal owns
    its whole counter -- STEP sets TIM15's period, so FLOW's input capture on
    TIM15_CH2 would count against a moving clock -- unless every net on that
    instance needs the same channel family, TIMx_CH: that line is the
    designer's word that they share one period (four EN lines on TIM3)."""
    on: dict = {}
    for net, role, sig in taken:
        inst = timer_instance(sig)
        if inst:
            on.setdefault(inst, []).append((net, role))
    return {inst: [n for n, _ in v] for inst, v in on.items()
            if len(v) > 1 and any(r != inst + "_CH" for _, r in v)}
