"""Load and validate the rules file."""
import json
import re
from dataclasses import dataclass, field

KNOWN_TYPES = ("string", "int", "float", "datetime")


class RulesError(Exception):
    """The rules file cannot be read or is not valid."""


@dataclass
class Field:
    name: str
    type: str


@dataclass
class Rules:
    name_pattern: str = ""
    max_bytes: int = 0
    max_age_days: int = 0
    max_future_minutes: int = 0
    csv_columns: list = field(default_factory=list)
    csv_min_rows: int = 0
    json_fields: list = field(default_factory=list)
    xml_root: str = ""
    xml_fields: list = field(default_factory=list)
    xml_encodings: list = field(default_factory=list)
    allow_bom: bool = False
    name_re: object = None


def supported_encoding(name):
    """True for ISO-8859-1 and windows-1252, compared without case."""
    return name.lower() in ("iso-8859-1", "windows-1252")


def _reject_constant(name):
    raise ValueError("invalid number " + name)


def _section(obj, key):
    value = obj.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("%s must be an object" % key)
    return value


def _typed(obj, key, kind, label):
    value = obj.get(key)
    if value is None:
        return {str: "", int: 0, bool: False, list: []}[kind]
    if kind is int and isinstance(value, bool):
        raise ValueError("%s must be a number" % label)
    if not isinstance(value, kind):
        raise ValueError("%s has the wrong type" % label)
    return value


def _fields(obj, key, label):
    out = []
    for item in _typed(obj, key, list, label):
        if item is None:
            item = {}
        if not isinstance(item, dict):
            raise ValueError("%s has the wrong type" % label)
        out.append(Field(_typed(item, "name", str, label), _typed(item, "type", str, label)))
    return out


def load(path):
    """Read and validate the rules file at path."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise RulesError("rules: %s" % exc)
    return parse(data)


def parse(data):
    """Validate rules from JSON bytes."""
    try:
        obj = json.loads(data.decode("utf-8", "replace"), parse_constant=_reject_constant)
        if obj is None:
            obj = {}
        if not isinstance(obj, dict):
            raise ValueError("top level must be an object")
        r = Rules()
        r.name_pattern = _typed(obj, "name_pattern", str, "name_pattern")
        r.max_bytes = _typed(obj, "max_bytes", int, "max_bytes")
        r.max_age_days = _typed(obj, "max_age_days", int, "max_age_days")
        r.max_future_minutes = _typed(obj, "max_future_minutes", int, "max_future_minutes")
        r.allow_bom = _typed(obj, "allow_bom", bool, "allow_bom")
        csv_obj, json_obj, xml_obj = _section(obj, "csv"), _section(obj, "json"), _section(obj, "xml")
        r.csv_columns = _fields(csv_obj, "columns", "csv.columns")
        r.csv_min_rows = _typed(csv_obj, "min_rows", int, "csv.min_rows")
        r.json_fields = _fields(json_obj, "fields", "json.fields")
        r.xml_root = _typed(xml_obj, "root", str, "xml.root")
        r.xml_fields = _fields(xml_obj, "fields", "xml.fields")
        r.xml_encodings = []
        for enc in _typed(xml_obj, "encodings", list, "xml.encodings"):
            if not isinstance(enc, str):
                raise ValueError("xml.encodings has the wrong type")
            r.xml_encodings.append(enc)
    except (ValueError, RecursionError) as exc:
        raise RulesError("rules: invalid JSON: %s" % exc)
    if r.name_pattern == "":
        raise RulesError("rules: name_pattern is required")
    try:
        r.name_re = re.compile(r.name_pattern)
    except re.error as exc:
        raise RulesError("rules: bad name_pattern: %s" % exc)
    if r.max_bytes < 0 or r.max_age_days < 0 or r.max_future_minutes < 0 or r.csv_min_rows < 0:
        raise RulesError("rules: limits must not be negative")
    for label, fields in (("csv.columns", r.csv_columns), ("json.fields", r.json_fields),
                          ("xml.fields", r.xml_fields)):
        for f in fields:
            if f.name == "":
                raise RulesError("rules: %s has a field with no name" % label)
            if f.type not in KNOWN_TYPES:
                raise RulesError('rules: %s field "%s" has unknown type "%s"' % (label, f.name, f.type))
    for enc in r.xml_encodings:
        if not supported_encoding(enc):
            raise RulesError('rules: xml.encodings has unsupported name "%s" '
                             "(use ISO-8859-1 or windows-1252)" % enc)
    return r
