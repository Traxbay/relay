"""Parse human durations like "1h30m" into seconds."""

UNITS = {"h": 3600, "m": 60, "s": 1}
ORDER = "hms"  # units must appear in this order, each at most once


def parse_duration(text):
    if not text:
        raise ValueError("empty duration")
    total, number, last = 0, "", -1
    for ch in text:
        if ch.isdigit():
            number += ch
            continue
        if ch not in UNITS:
            raise ValueError(f"unknown unit {ch!r} in {text!r}")
        if not number:
            raise ValueError(f"unit {ch!r} without a number in {text!r}")
        rank = ORDER.index(ch)
        if rank <= last:
            raise ValueError(f"unit {ch!r} repeated or out of order in {text!r}")
        total += int(number) * UNITS[ch]
        number, last = "", rank
    if number:
        raise ValueError(f"trailing number without a unit in {text!r}")
    return total
