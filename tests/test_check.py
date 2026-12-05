"""Rule tests: each rule ID fires and does not fire."""
import datetime as dt
import os
import unittest

from file_drop_watcher.check import check_file
from tests.helpers import BASE_RULES, NOW, TempDirMixin, make_rules, write

GOOD_CSV = "ts,temp_c,count,state\n2026-11-14T08:00:00Z,21.5,3,run\n"
GOOD_JSON = '{"machine":"M1","ts":"2026-11-14T08:00:00Z","value":1.5}'
GOOD_XML = '<?xml version="1.0" encoding="UTF-8"?>\n<Report><Machine>M1</Machine><Value>2.5</Value></Report>'


BASE_XML = {"root": "Report", "fields": [{"name": "Machine", "type": "string"}, {"name": "Value", "type": "float"}]}
BASE_CSV = BASE_RULES["csv"]


class CheckBase(TempDirMixin, unittest.TestCase):
    def rules_of(self, result):
        return [f.rule for f in result.failures]

    def run_check(self, name, content, rules=None, seen=None, now=NOW):
        path = write(os.path.join(self.tmp, name), content)
        return check_file(rules or make_rules(), path, now, seen)

    def messages(self, result, rule):
        return [f.message for f in result.failures if f.rule == rule]


class FileRules(CheckBase):
    def test_good_files_pass(self):
        self.assertEqual(self.run_check("LTH01_20261114T080000Z_0001.csv", GOOD_CSV).failures, [])
        self.assertEqual(self.run_check("LTH01_20261114T080000Z_0002.json", GOOD_JSON).failures, [])
        self.assertEqual(self.run_check("LTH01_20261114T080000Z_0003.xml", GOOD_XML).failures, [])

    def test_file001_empty(self):
        res = self.run_check("LTH01_20261114T080000Z_0001.csv", b"")
        self.assertEqual(self.rules_of(res), ["FILE001"])
        self.assertEqual(self.messages(res, "FILE001"), ["file is empty (0 bytes)"])

    def test_file002_too_big_and_limit_off(self):
        body = GOOD_CSV + "2026-11-14T08:01:00Z,21.5,3,run\n" * 10
        res = self.run_check("LTH01_20261114T080000Z_0001.csv", body, make_rules(max_bytes=50))
        self.assertEqual(self.rules_of(res), ["FILE002"])
        self.assertEqual(self.messages(res, "FILE002"), ["file is %d bytes, limit is 50" % len(body)])
        res = self.run_check("LTH01_20261114T080000Z_0002.csv", body, make_rules(max_bytes=0))
        self.assertEqual(res.failures, [])

    def test_file003_with_name001(self):
        res = self.run_check("LTH01_20261114T080000Z_0001.txt", "x", make_rules(name_pattern=r"\.txt$"))
        self.assertEqual(self.rules_of(res), ["FILE003", "NAME001"])
        self.assertEqual(self.messages(res, "NAME001"), ["extension is not csv, json or xml"])

    def test_file_rule_stops_content_checks(self):
        res = self.run_check("LTH01_20261114T080000Z_0001.csv", "not,a,header\n", make_rules(max_bytes=5))
        self.assertEqual(self.rules_of(res), ["FILE002"])


class NameRules(CheckBase):
    def test_name001_pattern_and_bad_date(self):
        res = self.run_check("bad name.csv", GOOD_CSV)
        self.assertEqual(self.rules_of(res), ["NAME001"])
        res = self.run_check("LTH01_20261314T080000Z_0001.csv", GOOD_CSV)
        self.assertEqual(self.messages(res, "NAME001"), ["time in name is not a valid UTC time"])

    def test_name002_future_boundary(self):
        # exactly 5 minutes ahead passes, 5 minutes and 1 second ahead fails
        res = self.run_check("LTH01_20261115T000500Z_0001.csv", GOOD_CSV)
        self.assertEqual(res.failures, [])
        res = self.run_check("LTH01_20261115T000501Z_0002.csv", GOOD_CSV)
        self.assertEqual(self.rules_of(res), ["NAME002"])
        self.assertEqual(self.messages(res, "NAME002"), ["time in name is more than 5 minutes in the future"])

    def test_name003_age_boundary_and_off(self):
        res = self.run_check("LTH01_20261108T000000Z_0001.csv", GOOD_CSV)
        self.assertEqual(res.failures, [])
        res = self.run_check("LTH01_20261107T235959Z_0002.csv", GOOD_CSV)
        self.assertEqual(self.messages(res, "NAME003"), ["time in name is more than 7 days old"])
        res = self.run_check("LTH01_20261107T235959Z_0003.csv", GOOD_CSV, make_rules(max_age_days=0))
        self.assertEqual(res.failures, [])

    def test_dup001_fires_and_nil_seen_skips(self):
        first = self.run_check("LTH01_20261114T080000Z_0001.csv", GOOD_CSV)
        res = self.run_check("LTH01_20261114T080000Z_0002.csv", GOOD_CSV, seen={first.sha256})
        self.assertEqual(self.rules_of(res), ["DUP001"])
        res = self.run_check("LTH01_20261114T080000Z_0003.csv", GOOD_CSV, seen=None)
        self.assertEqual(res.failures, [])
        res = self.run_check("LTH01_20261114T080000Z_0004.csv", GOOD_CSV, seen=set())
        self.assertEqual(res.failures, [])


class CsvRules(CheckBase):
    NAME = "LTH01_20261114T080000Z_0001.csv"

    def test_csv001_header(self):
        res = self.run_check(self.NAME, "ts,temp,count,state\n2026-11-14T08:00:00Z,1.5,3,run\n")
        self.assertEqual(self.rules_of(res), ["CSV001"])
        res = self.run_check(self.NAME, "ts,temp_c,state,count\n2026-11-14T08:00:00Z,1.5,run,3\n")
        self.assertEqual(self.rules_of(res), ["CSV001"])

    def test_csv001_bom_needs_allow_bom(self):
        body = b"\xef\xbb\xbf" + GOOD_CSV.encode()
        self.assertEqual(self.rules_of(self.run_check(self.NAME, body)), ["CSV001"])
        self.assertEqual(self.run_check(self.NAME, body, make_rules(allow_bom=True)).failures, [])

    def test_csv002_column_count_first_row_only(self):
        res = self.run_check(self.NAME, "ts,temp_c,count,state\n2026-11-14T08:00:00Z,1.5,3\n"
                             "2026-11-14T08:01:00Z,1.5\n")
        self.assertEqual(self.messages(res, "CSV002"), ["row 1 has 3 columns, expected 4"])

    def test_csv002_malformed_quote(self):
        res = self.run_check(self.NAME, 'ts,temp_c,count,state\n2026-11-14T08:00:00Z,1.5,3,"run\n')
        self.assertEqual(self.messages(res, "CSV002"),
                         ['malformed CSV: parse error on line 2, column 33: extraneous or missing " in quoted-field'])
        res = self.run_check(self.NAME, 'ts,temp_c,count,state\n2026-11-14T08:00:00Z,1.5,3,r"un\n')
        self.assertEqual(self.messages(res, "CSV002"),
                         ['malformed CSV: parse error on line 2, column 29: bare " in non-quoted-field'])

    def test_csv003_first_bad_cell_only(self):
        res = self.run_check(self.NAME, "ts,temp_c,count,state\n2026-11-14T08:00:00Z,abc,3,run\n"
                             "2026-11-14T08:01:00Z,1.5,x,run\n")
        self.assertEqual(self.messages(res, "CSV003"), ['row 1 col temp_c: "abc" is not a valid float'])

    def test_csv003_each_type(self):
        for row, text in [("bad,1.5,3,run", 'row 1 col ts: "bad" is not a valid RFC 3339 datetime'),
                          ("2026-11-14T08:00:00Z,1.5,3.0,run", 'row 1 col count: "3.0" is not a valid int'),
                          ("2026-11-14T08:00:00Z,NaN,3,run", 'row 1 col temp_c: "NaN" is not a valid float'),
                          ("2026-11-14T08:00:00Z,1.5,3, ", "row 1 col state: value is empty")]:
            res = self.run_check(self.NAME, "ts,temp_c,count,state\n" + row + "\n")
            self.assertEqual(self.messages(res, "CSV003"), [text], row)

    def test_csv004_min_rows(self):
        res = self.run_check(self.NAME, "ts,temp_c,count,state\n")
        self.assertEqual(self.messages(res, "CSV004"), ["0 data rows, minimum is 1"])
        res = self.run_check(self.NAME, "ts,temp_c,count,state\n", make_rules(csv={**BASE_CSV, "min_rows": 0}))
        self.assertEqual(res.failures, [])

    def test_quoted_fields_and_crlf(self):
        body = 'ts,temp_c,count,state\r\n2026-11-14T08:00:00Z,1.5,3,"run, fast"\r\n\r\n'
        self.assertEqual(self.run_check(self.NAME, body).failures, [])


class JsonRules(CheckBase):
    NAME = "LTH01_20261114T080000Z_0001.json"

    def test_json001_cases(self):
        for body in ['{"machine":', "[1,2]", "", GOOD_JSON + " {}", '{"value": NaN}']:
            res = self.run_check(self.NAME, body or b" ")
            self.assertEqual(self.rules_of(res), ["JSON001"], body)
        res = self.run_check(self.NAME, "[1]")
        self.assertEqual(self.messages(res, "JSON001"), ["top level is not an object"])

    def test_json001_bom_needs_allow_bom(self):
        body = b"\xef\xbb\xbf" + GOOD_JSON.encode()
        self.assertEqual(self.rules_of(self.run_check(self.NAME, body)), ["JSON001"])
        self.assertEqual(self.run_check(self.NAME, body, make_rules(allow_bom=True)).failures, [])

    def test_json002_missing_fields_listed(self):
        res = self.run_check(self.NAME, '{"machine":"M1"}')
        self.assertEqual(self.messages(res, "JSON002"), ["missing field: ts, value"])

    def test_json003_wrong_types(self):
        res = self.run_check(self.NAME, '{"machine":1,"ts":"yesterday","value":"high"}')
        self.assertEqual(self.messages(res, "JSON003"),
                         ["wrong type: machine must be string; ts must be datetime; value must be float"])

    def test_json_number_text_rules(self):
        self.assertEqual(self.run_check(self.NAME, GOOD_JSON.replace("1.5", "1e3")).failures, [])
        self.assertEqual(self.rules_of(self.run_check(self.NAME, GOOD_JSON.replace("1.5", "true"))), ["JSON003"])
        rules = make_rules(json={"fields": [{"name": "n", "type": "int"}]})
        self.assertEqual(self.run_check(self.NAME, '{"n": 5}', rules).failures, [])
        self.assertEqual(self.rules_of(self.run_check(self.NAME, '{"n": 5.0}', rules)), ["JSON003"])


class XmlRules(CheckBase):
    NAME = "LTH01_20261114T080000Z_0001.xml"

    def test_xml001_not_well_formed(self):
        bad = GOOD_XML.replace("</Value>", "")
        res = self.run_check(self.NAME, bad)
        self.assertEqual(self.rules_of(res), ["XML001"])
        self.assertEqual(self.messages(res, "XML001"),
                         ["not well-formed: XML syntax error on line 2: element <Value> closed by </Report>"])

    def test_xml001_roots_text_and_eof(self):
        cases = {"<a/><b/>": "not well-formed: 2 root elements, expected 1",
                 "<?xml version=\"1.0\"?>\n   ": "not well-formed: 0 root elements, expected 1",
                 "hello<Report/>": "not well-formed: text outside the root element",
                 "<Report/>trailing": "not well-formed: text outside the root element",
                 "<Report><Machine>": "not well-formed: XML syntax error on line 1: unexpected EOF",
                 "\xef\xbb\xbf<Report/>".encode("latin-1"): "not well-formed: text outside the root element"}
        for body, text in cases.items():
            res = self.run_check(self.NAME, body)
            self.assertEqual(self.messages(res, "XML001"), [text], body)

    def test_xml001_encoding_messages(self):
        body = b'<?xml version="1.0" encoding="ISO-8859-1"?>\n<Report><Machine>caf\xe9</Machine><Value>1</Value></Report>'
        res = self.run_check(self.NAME, body)
        self.assertEqual(self.messages(res, "XML001"),
                         ['not well-formed: xml: encoding "ISO-8859-1" declared but Decoder.CharsetReader is nil'])
        rules = make_rules(xml={**BASE_XML, "encodings": ["ISO-8859-1"]})
        self.assertEqual(self.run_check(self.NAME, body, rules).failures, [])
        koi = body.replace(b"ISO-8859-1", b"KOI8-R")
        self.assertEqual(self.messages(self.run_check(self.NAME, koi, rules), "XML001"),
                         ["unsupported encoding KOI8-R"])

    def test_xml001_windows_1252(self):
        rules = make_rules(xml={**BASE_XML, "encodings": ["windows-1252"]})
        euro = b'<?xml version="1.0" encoding="windows-1252"?>\n<Report><Machine>\x80</Machine><Value>1</Value></Report>'
        self.assertEqual(self.run_check(self.NAME, euro, rules).failures, [])
        undefined = euro.replace(b"\x80", b"\x81")
        self.assertEqual(self.messages(self.run_check(self.NAME, undefined, rules), "XML001"),
                         ["undefined byte 0x81"])

    def test_xml002_root(self):
        res = self.run_check(self.NAME, GOOD_XML.replace("Report", "Data"))
        self.assertEqual(self.messages(res, "XML002"), ['root element is "Data", expected "Report"'])

    def test_xml003_missing_children(self):
        res = self.run_check(self.NAME, "<Report><Machine>M1</Machine></Report>")
        self.assertEqual(self.messages(res, "XML003"), ["missing element: Value"])

    def test_xml004_bad_text_and_nested_text(self):
        res = self.run_check(self.NAME, GOOD_XML.replace("2.5", "n/a"))
        self.assertEqual(self.messages(res, "XML004"), ['Value: "n/a" is not a valid float'])
        nested = "<Report><Machine>M1</Machine><Value><x>2</x><y>.5</y></Value></Report>"
        self.assertEqual(self.run_check(self.NAME, nested).failures, [])

    def test_xml_namespace_prefix_dropped(self):
        body = '<r:Report xmlns:r="urn:x"><r:Machine>M1</r:Machine><r:Value>3</r:Value></r:Report>'
        self.assertEqual(self.run_check(self.NAME, body).failures, [])


class Ordering(CheckBase):
    def test_failures_sorted_by_rule(self):
        res = self.run_check("LTH01_20261107T000000Z_0001.csv", "ts,temp_c,count,state\n", make_rules(max_bytes=5))
        self.assertEqual(self.rules_of(res), ["FILE002", "NAME003"])
        first = self.run_check("MIL02_20261114T080000Z_0001.csv", GOOD_CSV)
        res = self.run_check("MIL02_20261116T080000Z_0002.csv", "ts,temp_c,count,state\n", seen=None)
        self.assertEqual(self.rules_of(res), ["CSV004", "NAME002"])
        self.assertTrue(first.sha256 != res.sha256)
