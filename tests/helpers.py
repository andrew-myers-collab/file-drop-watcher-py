"""Shared helpers for the tests."""
import datetime as dt
import json
import os
import tempfile

from file_drop_watcher import rules as rules_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = dt.datetime(2026, 11, 15, tzinfo=dt.timezone.utc)

BASE_RULES = {
    "name_pattern": r"^[A-Z]{2,4}[0-9]{2}_[0-9]{8}T[0-9]{6}Z_[0-9]{4}\.(csv|json|xml)$",
    "max_bytes": 1048576,
    "max_age_days": 7,
    "max_future_minutes": 5,
    "csv": {"columns": [{"name": "ts", "type": "datetime"}, {"name": "temp_c", "type": "float"},
                        {"name": "count", "type": "int"}, {"name": "state", "type": "string"}],
            "min_rows": 1},
    "json": {"fields": [{"name": "machine", "type": "string"}, {"name": "ts", "type": "datetime"},
                        {"name": "value", "type": "float"}]},
    "xml": {"root": "Report", "fields": [{"name": "Machine", "type": "string"},
                                          {"name": "Value", "type": "float"}]},
}


def make_rules(**changes):
    """Rules from BASE_RULES with top-level keys replaced."""
    data = dict(BASE_RULES)
    data.update(changes)
    return rules_mod.parse(json.dumps(data).encode("utf-8"))


def write(path, content):
    """Write str or bytes. Create the folder when needed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


class TempDirMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
