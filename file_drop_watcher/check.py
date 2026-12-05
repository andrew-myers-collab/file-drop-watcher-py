"""Run every rule on one file and return the failures."""
import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from . import csvparse, goish, xmlcheck

UTF8_BOM = b"\xef\xbb\xbf"
_NAME_TIME_RE = re.compile(r"_([0-9]{8}T[0-9]{6}Z)_", re.ASCII)
_NAME_TIME_FIELDS = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z", re.ASCII)


@dataclass
class Failure:
    rule: str
    message: str

    def as_dict(self):
        return {"rule": self.rule, "message": self.message}


@dataclass
class Result:
    sha256: str = ""
    failures: list = field(default_factory=list)  # sorted by rule ID


class _NumText(str):
    """Raw text of a JSON number, so the type check sees the digits as written."""


def _reject_constant(name):
    raise ValueError("invalid character in literal " + name)


def hash_file(path):
    """SHA-256 of a file as lower-case hex."""
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _ext(name):
    i = name.rfind(".")
    return name[i + 1:].lower() if i >= 0 else ""


def check_file(r, path, now, seen=None):
    """Run all checks on the file at path. now is an aware UTC datetime.

    seen holds content hashes that are already known (for DUP001); None skips DUP001.
    FILE rules stop the content checks. All other rules run on every file.
    """
    size = os.stat(path).st_size
    name = os.path.basename(path)
    ext = _ext(name)
    ext_ok = ext in ("csv", "json", "xml")

    file_fails = []
    if size == 0:
        file_fails.append(Failure("FILE001", "file is empty (0 bytes)"))
    if r.max_bytes > 0 and size > r.max_bytes:
        file_fails.append(Failure("FILE002", "file is %d bytes, limit is %d" % (size, r.max_bytes)))
    if not ext_ok:
        file_fails.append(Failure("FILE003", "extension is not csv, json or xml"))

    res = Result()
    res.failures.extend(file_fails)
    res.failures.extend(check_name(r, name, now, ext_ok))

    if file_fails:
        res.sha256 = hash_file(path)
    else:
        with open(path, "rb") as handle:
            data = handle.read()
        res.sha256 = hashlib.sha256(data).hexdigest()
        if seen is not None and res.sha256 in seen:
            res.failures.append(Failure("DUP001", "same content as an earlier file"))
        # The hash uses the raw bytes. The content checks can skip a BOM.
        content = data[len(UTF8_BOM):] if r.allow_bom and data.startswith(UTF8_BOM) else data
        if ext == "csv":
            res.failures.extend(check_csv(content, r))
        elif ext == "json":
            res.failures.extend(check_json(content, r))
        elif ext == "xml":
            res.failures.extend(check_xml(content, r))
    res.failures.sort(key=lambda f: f.rule)  # stable sort
    return res


def check_name(r, name, now, ext_ok):
    """NAME001 to NAME003. ext_ok is false when FILE003 fired."""
    import datetime as dt
    if not r.name_re.search(name):
        return [Failure("NAME001", "name does not match the name pattern")]
    if not ext_ok:
        return [Failure("NAME001", "extension is not csv, json or xml")]
    m = _NAME_TIME_RE.search(name)
    if m is None:
        return []
    try:
        y, mo, d, h, mi, s = (int(x) for x in _NAME_TIME_FIELDS.fullmatch(m.group(1)).groups())
        t = dt.datetime(y, mo, d, h, mi, s, tzinfo=dt.timezone.utc)
    except ValueError:
        return [Failure("NAME001", "time in name is not a valid UTC time")]
    out = []
    if t > now + dt.timedelta(minutes=r.max_future_minutes):
        out.append(Failure("NAME002", "time in name is more than %d minutes in the future"
                           % r.max_future_minutes))
    if r.max_age_days > 0 and t < now - dt.timedelta(days=r.max_age_days):
        out.append(Failure("NAME003", "time in name is more than %d days old" % r.max_age_days))
    return out


def valid_type(text, typ):
    """Return None when text fits the rules type, or the reason as text."""
    if typ == "string":
        if text.strip() == "":
            return "value is empty"
    elif typ == "int":
        if not goish.valid_int(text):
            return "%s is not a valid int" % goish.quote(text)
    elif typ == "float":
        if not goish.valid_float(text):
            return "%s is not a valid float" % goish.quote(text)
    elif typ == "datetime":
        if not goish.valid_rfc3339(text):
            return "%s is not a valid RFC 3339 datetime" % goish.quote(text)
    else:
        return "unknown type %s" % goish.quote(typ)
    return None


def check_csv(data, r):
    """CSV001 to CSV004. Row numbers count data rows from 1."""
    try:
        recs = csvparse.read_all(data)
    except csvparse.CsvError as exc:
        return [Failure("CSV002", "malformed CSV: " + str(exc))]
    cols = r.csv_columns
    if not recs or recs[0] != [c.name for c in cols]:
        return [Failure("CSV001", "header row does not match the rules columns")]
    rows = recs[1:]
    want = len(cols)
    out = []
    for i, row in enumerate(rows, start=1):
        if len(row) != want:
            out.append(Failure("CSV002", "row %d has %d columns, expected %d" % (i, len(row), want)))
            break
    bad = None
    for i, row in enumerate(rows, start=1):
        if len(row) != want:
            continue
        for col, cell in zip(cols, row):
            reason = valid_type(cell, col.type)
            if reason:
                bad = Failure("CSV003", "row %d col %s: %s" % (i, col.name, reason))
                break
        if bad:
            break
    if bad:
        out.append(bad)
    if len(rows) < r.csv_min_rows:
        out.append(Failure("CSV004", "%d data rows, minimum is %d" % (len(rows), r.csv_min_rows)))
    return out


def _json_type_ok(value, typ):
    if typ in ("string", "datetime"):
        return isinstance(value, str) and not isinstance(value, _NumText) and valid_type(value, typ) is None
    if typ in ("int", "float"):
        return isinstance(value, _NumText) and valid_type(str(value), typ) is None
    return False


def check_json(data, r):
    """JSON001 to JSON003."""
    text = data.decode("utf-8", "replace")
    dec = json.JSONDecoder(parse_int=_NumText, parse_float=_NumText, parse_constant=_reject_constant)
    start = len(text) - len(text.lstrip(" \t\r\n"))
    try:
        top, end = dec.raw_decode(text, start)
    except (ValueError, RecursionError) as exc:
        return [Failure("JSON001", "not valid JSON: " + str(exc))]
    if text[end:].strip(" \t\r\n") != "":
        return [Failure("JSON001", "extra data after the JSON value")]
    if not isinstance(top, dict):
        return [Failure("JSON001", "top level is not an object")]
    missing, wrong = [], []
    for f in r.json_fields:
        if f.name not in top:
            missing.append(f.name)
        elif not _json_type_ok(top[f.name], f.type):
            wrong.append(f.name + " must be " + f.type)
    out = []
    if missing:
        out.append(Failure("JSON002", "missing field: " + ", ".join(missing)))
    if wrong:
        out.append(Failure("JSON003", "wrong type: " + "; ".join(wrong)))
    return out


def check_xml(data, r):
    """XML001 to XML004."""
    try:
        root, texts = xmlcheck.read(data, r.xml_encodings)
    except xmlcheck.XmlProblem as exc:
        return [Failure("XML001", str(exc))]
    out = []
    if root != r.xml_root:
        out.append(Failure("XML002", "root element is %s, expected %s" % (goish.quote(root), goish.quote(r.xml_root))))
    missing, bad = [], []
    for f in r.xml_fields:
        if f.name not in texts:
            missing.append(f.name)
            continue
        reason = valid_type(texts[f.name], f.type)
        if reason:
            bad.append("%s: %s" % (f.name, reason))
    if missing:
        out.append(Failure("XML003", "missing element: " + ", ".join(missing)))
    if bad:
        out.append(Failure("XML004", "; ".join(bad)))
    return out
