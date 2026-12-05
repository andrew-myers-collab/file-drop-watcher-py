"""Scan behavior: moves, log, duplicates, recursion, stable-size test and webhook."""
import hashlib
import hmac
import http.server
import io
import json
import os
import threading
import unittest

from file_drop_watcher import goish
from file_drop_watcher.drop import Options, Summary, scan
from file_drop_watcher.webhook import Webhook
from tests.helpers import NOW, TempDirMixin, make_rules, write

GOOD = "ts,temp_c,count,state\n2026-11-14T08:00:00Z,21.5,3,run\n"


def name(seq, day=14):
    return "LTH01_202611%02dT080000Z_%04d.csv" % (day, seq)


class DropBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.drop = os.path.join(self.tmp, "drop")
        os.makedirs(self.drop)
        self.rules = make_rules()

    def scan(self, **kw):
        kw.setdefault("sleep", lambda _s: None)
        return scan(Options(dir=self.drop, rules=self.rules, now=NOW, **kw))

    def log(self):
        with open(os.path.join(self.drop, "alerts.log"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle.read().splitlines()]


class Moves(DropBase):
    def test_accept_and_quarantine_with_reason_file(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        write(os.path.join(self.drop, name(2)), b"")
        summary, err = self.scan()
        self.assertIsNone(err)
        self.assertEqual((summary.scanned, summary.accepted, summary.quarantined, summary.skipped), (2, 1, 1, 0))
        self.assertTrue(os.path.exists(os.path.join(self.drop, "accepted", name(1))))
        self.assertTrue(os.path.exists(os.path.join(self.drop, "quarantine", name(2))))
        with open(os.path.join(self.drop, "quarantine", name(2) + ".reason.json"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text, '{\n  "file": "%s",\n  "sha256": "%s",\n  "failures": [\n    {\n      "rule": "FILE001",\n'
                               '      "message": "file is empty (0 bytes)"\n    }\n  ]\n}\n'
                         % (name(2), hashlib.sha256(b"").hexdigest()))

    def test_log_lines(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        write(os.path.join(self.drop, name(2)), b"")
        self.scan()
        self.assertEqual(self.log(), [
            {"time": "2026-11-15T00:00:00Z", "file": name(1), "action": "accepted", "rule": "", "message": "ok"},
            {"time": "2026-11-15T00:00:00Z", "file": name(2), "action": "quarantined", "rule": "FILE001",
             "message": "file is empty (0 bytes)"}])

    def test_log_appends_and_is_not_scanned(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        self.scan()
        summary, _err = self.scan()
        self.assertEqual(summary.scanned, 0)
        write(os.path.join(self.drop, name(2), ), GOOD.replace("21.5", "22.5"))
        self.scan()
        self.assertEqual(len(self.log()), 2)

    def test_taken_name_gets_a_number(self):
        write(os.path.join(self.drop, "quarantine", name(2)), "old")
        write(os.path.join(self.drop, name(2)), b"")
        self.scan()
        self.assertTrue(os.path.exists(os.path.join(self.drop, "quarantine", name(2) + ".1")))
        self.assertTrue(os.path.exists(os.path.join(self.drop, "quarantine", name(2) + ".1.reason.json")))

    def test_dup_against_accepted_folder_and_within_pass(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        self.scan()
        write(os.path.join(self.drop, name(2)), GOOD)
        write(os.path.join(self.drop, name(3)), GOOD.replace("21.5", "30.5"))
        write(os.path.join(self.drop, name(4)), GOOD.replace("21.5", "30.5"))
        summary, _err = self.scan()
        self.assertEqual(summary.rules, {"DUP001": 2})
        self.assertTrue(os.path.exists(os.path.join(self.drop, "accepted", name(3))))
        self.assertTrue(os.path.exists(os.path.join(self.drop, "quarantine", name(4))))

    def test_sidecar_escapes_html_like_go(self):
        write(os.path.join(self.drop, "a&b.csv"), GOOD)
        self.scan()
        with open(os.path.join(self.drop, "quarantine", "a&b.csv.reason.json"), encoding="utf-8") as handle:
            self.assertIn('"file": "a\\u0026b.csv"', handle.read())
        self.assertEqual(self.log()[0]["file"], "a&b.csv")

    def test_sub_folders_ignored_without_recursive(self):
        write(os.path.join(self.drop, "line1", name(1)), GOOD)
        summary, _err = self.scan()
        self.assertEqual(summary.scanned, 0)

    def test_summary_text(self):
        s = Summary(scanned=3, accepted=1, quarantined=2, rules={"XML001": 2, "CSV001": 10})
        self.assertEqual(str(s), "scanned 3, accepted 1, quarantined 2, skipped 0\nCSV001   10\nXML001   2\n")
        self.assertEqual((s.exit_code(), Summary().exit_code()), (1, 0))


class Recursive(DropBase):
    def test_walk_rules(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        write(os.path.join(self.drop, "b", name(2)), GOOD.replace("21.5", "22.5"))
        write(os.path.join(self.drop, ".hidden", name(3)), GOOD.replace("21.5", "23.5"))
        write(os.path.join(self.drop, "accepted", "keep", name(4)), GOOD.replace("21.5", "24.5"))
        summary, _err = self.scan(recursive=True)
        self.assertEqual(summary.scanned, 2)
        self.assertEqual([e["file"] for e in self.log()], [name(1), "b/" + name(2)])
        self.assertTrue(os.path.exists(os.path.join(self.drop, ".hidden", name(3))))
        self.assertTrue(os.path.exists(os.path.join(self.drop, "accepted", "b", name(2))))

    def test_dup_across_accepted_sub_folders(self):
        write(os.path.join(self.drop, "accepted", "old", name(1)), GOOD)
        write(os.path.join(self.drop, "line1", name(2)), GOOD)
        summary, _err = self.scan(recursive=True)
        self.assertEqual(summary.rules, {"DUP001": 1})
        self.assertTrue(os.path.exists(os.path.join(self.drop, "quarantine", "line1", name(2))))

    def test_name_order_inside_a_folder(self):
        write(os.path.join(self.drop, "z" + name(1)), GOOD)
        write(os.path.join(self.drop, "a", name(2)), GOOD.replace("21.5", "22.5"))
        write(os.path.join(self.drop, "B.csv"), GOOD.replace("21.5", "23.5"))
        self.scan(recursive=True)
        self.assertEqual([e["file"] for e in self.log()], ["B.csv", "a/" + name(2), "z" + name(1)])

    @unittest.skipUnless(hasattr(os, "symlink"), "no symlink")
    def test_symlinks_are_skipped(self):
        real = write(os.path.join(self.tmp, "outside", name(1)), GOOD)
        try:
            os.symlink(real, os.path.join(self.drop, name(2)))
            os.symlink(os.path.dirname(real), os.path.join(self.drop, "linked"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not allowed here")
        summary, _err = self.scan(recursive=True)
        self.assertEqual(summary.scanned, 0)


class Stability(DropBase):
    def test_changed_file_is_skipped_in_scan_mode(self):
        path = write(os.path.join(self.drop, name(1)), GOOD)

        def grow(_seconds):
            with open(path, "ab") as handle:
                handle.write(b"2026-11-14T08:01:00Z,21.5,3,run\n")

        summary, err = self.scan(sleep=grow)
        self.assertIsNone(err)
        self.assertEqual((summary.scanned, summary.skipped), (0, 1))
        self.assertTrue(os.path.exists(path))

    def test_watch_mode_needs_two_equal_looks(self):
        write(os.path.join(self.drop, name(1)), GOOD)
        prev = {}
        first, _err = self.scan(prev=prev)
        self.assertEqual((first.scanned, first.skipped), (0, 1))
        self.assertIn(name(1), prev)
        second, _err = self.scan(prev=prev)
        self.assertEqual((second.scanned, second.accepted), (1, 1))
        self.assertEqual(prev, {})


class WebhookTests(DropBase):
    def serve(self, status=200):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.append((self.headers, body))
                self.send_response(status)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/hooks/drop" % server.server_address[1], seen

    def test_body_matches_documented_example(self):
        hook = Webhook("http://example.invalid/hooks/drop")
        body = hook.body("2026-11-15T00:00:00Z", "drop", Summary(scanned=2, accepted=1, quarantined=1),
                         [("LTH01_20261114T090000Z_0002.csv", "FILE001", "file is empty (0 bytes)")])
        self.assertEqual(body.decode(),
                         '{"time":"2026-11-15T00:00:00Z","dir":"drop","scanned":2,"accepted":1,"quarantined":1,'
                         '"skipped":0,"failures":[{"file":"LTH01_20261114T090000Z_0002.csv","rule":"FILE001",'
                         '"message":"file is empty (0 bytes)"}]}')

    def test_post_after_quarantine_with_signature(self):
        url, seen = self.serve()
        write(os.path.join(self.drop, name(1)), b"")
        summary, err = self.scan(webhook=Webhook(url, 5.0, "secret"))
        self.assertIsNone(err)
        self.assertEqual(len(seen), 1)
        headers, body = seen[0]
        self.assertEqual(headers["Content-Type"], "application/json")
        want = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-Signature-256"], want)
        self.assertEqual(json.loads(body)["quarantined"], 1)

    def test_no_post_when_nothing_is_quarantined(self):
        url, seen = self.serve()
        write(os.path.join(self.drop, name(1)), GOOD)
        self.scan(webhook=Webhook(url))
        self.assertEqual(seen, [])

    def test_failed_webhook_is_logged_and_keeps_the_result(self):
        url, _seen = self.serve(status=500)
        write(os.path.join(self.drop, name(1)), b"")
        errw = io.StringIO()
        summary, err = self.scan(webhook=Webhook(url), errw=errw)
        self.assertIsNone(err)
        self.assertEqual(summary.exit_code(), 1)
        self.assertIn("webhook: server answered 500", errw.getvalue())
        last = self.log()[-1]
        self.assertEqual((last["action"], last["file"], last["rule"]), ("webhook-failed", "", ""))
        self.assertNotIn(url, errw.getvalue())
