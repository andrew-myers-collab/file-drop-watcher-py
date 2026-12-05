"""Tests for the helpers that copy Go behavior, and for the CSV reader."""
import unittest

from file_drop_watcher import csvparse, goish
from file_drop_watcher.charset import CharsetError, decode_8bit


class Numbers(unittest.TestCase):
    def test_valid_int(self):
        for ok in ["0", "-5", "+7", "9223372036854775807"]:
            self.assertTrue(goish.valid_int(ok), ok)
        for bad in ["", "1.0", " 1", "1_000", "9223372036854775808", "0x10", "٣"]:
            self.assertFalse(goish.valid_int(bad), bad)

    def test_valid_float(self):
        for ok in ["1", "-1.5", ".5", "5.", "1e3", "1E-3", "0x1p-2"]:
            self.assertTrue(goish.valid_float(ok), ok)
        for bad in ["", "abc", "NaN", "Inf", "-inf", "1e999", " 1.5", "1_0.5", "."]:
            self.assertFalse(goish.valid_float(bad), bad)


class Times(unittest.TestCase):
    def test_rfc3339(self):
        for ok in ["2026-11-14T08:00:00Z", "2026-11-14T08:00:00.123+01:00", "2024-02-29T00:00:00-05:30"]:
            self.assertTrue(goish.valid_rfc3339(ok), ok)
        for bad in ["2026-11-14 08:00:00Z", "2026-11-14T08:00:00", "2026-02-29T00:00:00Z",
                    "2026-13-01T00:00:00Z", "2026-11-14T24:00:00Z", "2026-11-14t08:00:00Z"]:
            self.assertFalse(goish.valid_rfc3339(bad), bad)

    def test_parse_gives_utc(self):
        t = goish.parse_rfc3339("2026-11-14T08:00:00+02:00")
        self.assertEqual(t.isoformat(), "2026-11-14T06:00:00+00:00")

    def test_duration(self):
        self.assertEqual(goish.parse_duration("5s"), 5.0)
        self.assertAlmostEqual(goish.parse_duration("1m30s"), 90.0)
        self.assertAlmostEqual(goish.parse_duration("200ms"), 0.2)
        self.assertEqual(goish.parse_duration("0"), 0.0)
        for bad in ["", "5", "s", "1x", "-"]:
            with self.assertRaises(ValueError, msg=bad):
                goish.parse_duration(bad)


class Text(unittest.TestCase):
    def test_quote(self):
        self.assertEqual(goish.quote('a"b'), '"a\\"b"')
        self.assertEqual(goish.quote("a\nb\x01"), '"a\\nb\\x01"')
        self.assertEqual(goish.quote("café"), '"café"')

    def test_json_escapes_like_go(self):
        self.assertEqual(goish.dumps({"a": "<&>"}), '{"a":"\\u003c\\u0026\\u003e"}')
        self.assertEqual(goish.dumps({"a": "<"}, escape_html=False), '{"a":"<"}')
        self.assertEqual(goish.dumps({"a": [1]}, indent=2), '{\n  "a": [\n    1\n  ]\n}')


class Charsets(unittest.TestCase):
    def test_windows_1252(self):
        self.assertEqual(decode_8bit("windows-1252", b"5 \x80 \x93x\x94"), "5 € “x”")
        with self.assertRaisesRegex(CharsetError, "undefined byte 0x8D"):
            decode_8bit("WINDOWS-1252", b"\x8d")

    def test_latin1_and_unknown(self):
        self.assertEqual(decode_8bit("iso-8859-1", b"\xe9\x81"), "é\x81")
        with self.assertRaisesRegex(CharsetError, "unsupported encoding KOI8-R"):
            decode_8bit("KOI8-R", b"x")


class CsvReader(unittest.TestCase):
    def test_records(self):
        self.assertEqual(csvparse.read_all(b'a,b\r\n\r\n"x, y","q""r"\n,\n'),
                         [["a", "b"], ["x, y", 'q"r'], ["", ""]])

    def test_multiline_quoted_field_and_no_final_newline(self):
        self.assertEqual(csvparse.read_all(b'a,"b\nc"\nd,e'), [["a", "b\nc"], ["d", "e"]])

    def test_empty_input(self):
        self.assertEqual(csvparse.read_all(b""), [])

    def test_errors(self):
        for data in [b'a,b"c\n', b'"a"b,c\n', b'"abc\n']:
            with self.assertRaises(csvparse.CsvError, msg=data):
                csvparse.read_all(data)
