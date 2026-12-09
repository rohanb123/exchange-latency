"""Exact integer-nanosecond time handling. Never route epoch nanoseconds through float."""
from __future__ import annotations

import calendar
import time

_HAS_MONO_RAW = hasattr(time, "CLOCK_MONOTONIC_RAW")
MONO_SOURCE = "CLOCK_MONOTONIC_RAW" if _HAS_MONO_RAW else "monotonic_ns"


def now_real_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_REALTIME)


if _HAS_MONO_RAW:
    def now_mono_ns() -> int:
        return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
else:  # pragma: no cover
    now_mono_ns = time.monotonic_ns


def rfc3339_to_ns(s: str) -> int:
    """'2026-12-08T22:24:54.009753Z' -> exact int ns since epoch (UTC).

    Accepts 'Z' or '+00:00' suffix and 0..9 fractional digits.
    """
    if s.endswith("Z"):
        s = s[:-1]
    elif s.endswith("+00:00"):
        s = s[:-6]
    else:
        raise ValueError(f"non-UTC timestamp: {s!r}")
    date, _, clock = s.partition("T")
    y, mo, d = (int(x) for x in date.split("-"))
    hms, _, frac = clock.partition(".")
    h, mi, sec = (int(x) for x in hms.split(":"))
    if len(frac) > 9:
        raise ValueError(f"too many fractional digits: {s!r}")
    secs = calendar.timegm((y, mo, d, h, mi, sec, 0, 0, 0))
    return secs * 1_000_000_000 + int((frac or "0").ljust(9, "0"))


def micros_str_to_ns(s: str | int) -> int:
    return int(s) * 1_000


def millis_to_ns(v: str | int) -> int:
    return int(v) * 1_000_000


def epoch_seconds_str_to_ns(s: str) -> int:
    """'1796768720.582' -> ns, exact (string decimal parsing)."""
    s = str(s)
    whole, _, frac = s.partition(".")
    return int(whole) * 1_000_000_000 + int((frac or "0").ljust(9, "0")[:9])
