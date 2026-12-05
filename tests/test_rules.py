"""Rules file tests."""
import json
import os
import unittest

from file_drop_watcher import rules
from tests.helpers import BASE_RULES, ROOT, TempDirMixin, make_rules, write


def parse(**changes):
    data = dict(BASE_RULES)
    data.update(changes)
    return rules.parse(json.dumps(data).encode())


class RulesTests(TempDirMixin, unittest.TestCase):
    def test_sample_rules_load(self):
        r = rules.load(os.path.join(ROOT, "samples", "rules.json"))
        self.assertEqual((r.max_bytes, r.max_age_days, r.max_future_minutes), (1048576, 7, 5))
        self.assertEqual([c.name for c in r.csv_columns], ["ts", "temp_c", "count", "state"])
        self.assertFalse(r.allow_bom)
        r2 = rules.load(os.path.join(ROOT, "samples", "rules_v2.json"))
        self.assertTrue(r2.allow_bom)
        self.assertEqual(r2.xml_encodings, ["ISO-8859-1", "windows-1252"])

    def test_missing_file(self):
        with self.assertRaises(rules.RulesError):
            rules.load(os.path.join(self.tmp, "none.json"))

    def test_invalid_json_and_wrong_types(self):
        for text in ["{", "[]", '{"name_pattern": 5}', '{"name_pattern": "a", "max_bytes": 1.5}',
                     '{"name_pattern": "a", "max_bytes": true}', '{"name_pattern": "a", "csv": []}']:
            with self.assertRaises(rules.RulesError, msg=text):
                rules.parse(text.encode())

    def test_name_pattern_required_and_valid(self):
        with self.assertRaisesRegex(rules.RulesError, "name_pattern is required"):
            rules.parse(b"{}")
        with self.assertRaisesRegex(rules.RulesError, "bad name_pattern"):
            parse(name_pattern="(")

    def test_negative_limits(self):
        for key in ("max_bytes", "max_age_days", "max_future_minutes"):
            with self.assertRaisesRegex(rules.RulesError, "must not be negative"):
                parse(**{key: -1})
        with self.assertRaisesRegex(rules.RulesError, "must not be negative"):
            parse(csv={"columns": [], "min_rows": -1})

    def test_unknown_type_and_empty_name(self):
        with self.assertRaisesRegex(rules.RulesError, 'unknown type "date"'):
            parse(json={"fields": [{"name": "a", "type": "date"}]})
        with self.assertRaisesRegex(rules.RulesError, "no name"):
            parse(xml={"root": "R", "fields": [{"name": "", "type": "int"}]})

    def test_encodings(self):
        r = parse(xml={"root": "R", "encodings": ["iso-8859-1", "WINDOWS-1252"]})
        self.assertEqual(len(r.xml_encodings), 2)
        with self.assertRaisesRegex(rules.RulesError, "unsupported name"):
            parse(xml={"root": "R", "encodings": ["KOI8-R"]})

    def test_null_values_use_defaults(self):
        r = parse(max_bytes=None, csv=None, allow_bom=None)
        self.assertEqual((r.max_bytes, r.csv_columns, r.allow_bom), (0, [], False))

    def test_make_rules_helper(self):
        self.assertEqual(make_rules().name_re.pattern, BASE_RULES["name_pattern"])
        write(os.path.join(self.tmp, "r.json"), json.dumps(BASE_RULES))
        self.assertEqual(rules.load(os.path.join(self.tmp, "r.json")).max_age_days, 7)
