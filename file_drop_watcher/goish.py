"""Small helpers that give the same results as the Go original: quoting, numbers, times, durations, JSON."""
import json
import re

_INT_RE = re.compile(r"[+-]?[0-9]+", re.ASCII)
_DEC_FLOAT_RE = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?", re.ASCII)
_HEX_FLOAT_RE = re.compile(
    r"[+-]?0[xX]([0-9a-fA-F]+\.?[0-9a-fA-F]*|\.[0-9a-fA-F]+)[pP][+-]?[0-9]+", re.ASCII)
_TIME_RE = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})([.,][0-9]+)?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})", re.ASCII)
_DUR_RE = re.compile(r"([0-9]*\.?[0-9]*)(ns|us|\u00b5s|\u03bcs|ms|s|m|h)", re.ASCII)
_DUR_UNITS = {"ns": 1e-9, "us": 1e-6, "\u00b5s": 1e-6, "\u03bcs": 1e-6, "ms": 1e-3, "s": 1.0, "m": 60.0, "h": 3600.0}

_ESCAPES = {"\a": "\\a", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\v": "\\v",
            '"': '\\"', "\\": "\\\\"}


def quote(s):
    """Quote a string like the Go %q verb."""
    out = ['"']
    for ch in s:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ch.isprintable():
            out.append(ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append("\\x%02x" % ord(ch))
        elif ord(ch) < 0x10000:
            out.append("\\u%04x" % ord(ch))
        else:
            out.append("\\U%08x" % ord(ch))
    out.append('"')
    return "".join(out)


def valid_int(s):
    """True when s is a base 10 int64 (optional sign, digits only)."""
    return bool(_INT_RE.fullmatch(s)) and -(2 ** 63) <= int(s) < 2 ** 63


def valid_float(s):
    """True when s is a finite float. NaN, Inf and out-of-range numbers are not valid."""
    try:
        if _DEC_FLOAT_RE.fullmatch(s):
            f = float(s)
        elif _HEX_FLOAT_RE.fullmatch(s):
            f = float.fromhex(s)
        else:
            return False
    except (ValueError, OverflowError):
        return False
    return f - f == 0  # false for inf and nan


def _split_time(s):
    """Check the fields of an RFC 3339 string. Return (fields, offset minutes) or raise ValueError."""
    m = _TIME_RE.fullmatch(s)
    if not m:
        raise ValueError("bad RFC 3339 time")
    y, mo, d, h, mi, sec = (int(m.group(i)) for i in range(1, 7))
    leap = y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if not (1 <= mo <= 12 and 1 <= d <= days[mo - 1] and h <= 23 and mi <= 59 and sec <= 59):
        raise ValueError("time field out of range")
    minutes = 0
    zone = m.group(8)
    if zone != "Z":
        zh, zm = int(zone[1:3]), int(zone[4:6])
        if zh > 24 or zm > 60:
            raise ValueError("zone out of range")
        minutes = (zh * 60 + zm) * (-1 if zone[0] == "-" else 1)
    micro = int((m.group(7) or ".0")[1:7].ljust(6, "0"))
    return (y, mo, d, h, mi, sec, micro), minutes


def valid_rfc3339(s):
    """True when s is a valid RFC 3339 time."""
    try:
        _split_time(s)
    except ValueError:
        return False
    return True


def parse_rfc3339(s):
    """Return an aware UTC datetime for an RFC 3339 string. Raise ValueError when it is not valid."""
    import datetime as dt
    fields, minutes = _split_time(s)
    try:
        return dt.datetime(*fields, tzinfo=dt.timezone.utc) - dt.timedelta(minutes=minutes)
    except OverflowError as exc:
        raise ValueError(str(exc))


def parse_duration(s):
    """Parse a Go duration such as 5s, 200ms or 1m30s into seconds. Raise ValueError when bad."""
    orig = s
    sign = 1.0
    if s[:1] in "+-" and s:
        sign = -1.0 if s[0] == "-" else 1.0
        s = s[1:]
    if s == "0":
        return 0.0
    if s == "":
        raise ValueError("invalid duration " + quote(orig))
    total = 0.0
    while s:
        m = _DUR_RE.match(s)
        if not m or m.group(1) in ("", "."):
            raise ValueError("invalid duration " + quote(orig))
        total += float(m.group(1)) * _DUR_UNITS[m.group(2)]
        s = s[m.end():]
    return sign * total


def dumps(obj, indent=None, escape_html=True):
    """Serialize to JSON the way Go encoding/json does (compact, or indented by 2 spaces)."""
    if indent is None:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=indent)
    if escape_html:
        text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
