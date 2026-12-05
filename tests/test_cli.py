"""Command line tests: exit codes, options, input errors."""
import io
import os
import unittest

import json

from file_drop_watcher import VERSION, cli
from tests.helpers import BASE_RULES, TempDirMixin, write

GOOD = "ts,temp_c,count,state\n2026-11-14T08:00:00Z,21.5,3,run\n"
NOW = "2026-11-15T00:00:00Z"


def run(args):
    out, err = io.StringIO(), io.StringIO()
    code = cli.run(args, out, err)
    return code, out.getvalue(), err.getvalue()


class CliBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.rules = write(os.path.join(self.tmp, "rules", "rules.json"), json.dumps(BASE_RULES))
        self.drop = os.path.join(self.tmp, "drop")
        os.makedirs(self.drop)


class Basics(CliBase):
    def test_version(self):
        self.assertEqual(run(["version"]), (0, "file-drop-watcher %s\n" % VERSION, ""))
        self.assertEqual(VERSION, "0.1.0")

    def test_no_arguments_and_unknown_command(self):
        code, out, err = run([])
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("usage:"))
        code, _out, err = run(["run"])
        self.assertEqual(code, 2)
        self.assertIn('unknown command "run"', err)


class ScanInput(CliBase):
    def test_scan_missing_options(self):
        self.assertEqual(run(["scan", "--rules", self.rules])[0], 2)
        self.assertEqual(run(["scan", "--dir", self.drop])[0], 2)

    def test_scan_wrong_option_and_extra_argument(self):
        self.assertEqual(run(["scan", "--dir", self.drop, "--rules", self.rules, "--bogus"])[0], 2)
        self.assertEqual(run(["scan", "--dir", self.drop, "--rules", self.rules, "extra"])[0], 2)

    def test_scan_bad_rules_and_missing_rules_file(self):
        bad = write(os.path.join(self.tmp, "bad.json"), "{")
        code, _out, err = run(["scan", "--dir", self.drop, "--rules", bad])
        self.assertEqual(code, 2)
        self.assertIn("error: rules: invalid JSON", err)
        self.assertEqual(run(["scan", "--dir", self.drop, "--rules", os.path.join(self.tmp, "none.json")])[0], 2)

    def test_scan_bad_now(self):
        code, _out, err = run(["scan", "--dir", self.drop, "--rules", self.rules, "--now", "today"])
        self.assertEqual(code, 2)
        self.assertIn("bad --now", err)

    def test_scan_bad_webhook_options(self):
        base = ["scan", "--dir", self.drop, "--rules", self.rules]
        self.assertEqual(run(base + ["--webhook", "ftp://example.invalid/x"])[0], 2)
        self.assertEqual(run(base + ["--webhook", "not a url"])[0], 2)
        self.assertEqual(run(base + ["--webhook", "https://example.invalid/x", "--webhook-timeout", "0s"])[0], 2)
        self.assertEqual(run(base + ["--webhook", "https://example.invalid/x", "--webhook-timeout", "abc"])[0], 2)

    def test_go_style_option_forms(self):
        write(os.path.join(self.drop, "LTH01_20261114T080000Z_0001.csv"), GOOD)
        code, out, _err = run(["scan", "-dir=" + self.drop, "-rules", self.rules, "--now=" + NOW, "-recursive=false"])
        self.assertEqual((code, out), (0, "scanned 1, accepted 1, quarantined 0, skipped 0\n"))

    def test_empty_empty_dir_gives_exit_0(self):
        code, out, _err = run(["scan", "--dir", self.drop, "--rules", self.rules, "--now", NOW])
        self.assertEqual((code, out), (0, "scanned 0, accepted 0, quarantined 0, skipped 0\n"))

    def test_scan_exit_codes(self):
        write(os.path.join(self.drop, "LTH01_20261114T080000Z_0001.csv"), GOOD)
        self.assertEqual(run(["scan", "--dir", self.drop, "--rules", self.rules, "--now", NOW])[0], 0)
        write(os.path.join(self.drop, "LTH01_20261114T090000Z_0002.csv"), b"")
        code, out, _err = run(["scan", "--dir", self.drop, "--rules", self.rules, "--now", NOW])
        self.assertEqual(code, 1)
        self.assertEqual(out, "scanned 1, accepted 0, quarantined 1, skipped 0\nFILE001  1\n")

    def test_scan_dir_is_a_file(self):
        path = write(os.path.join(self.tmp, "file.txt"), "x")
        self.assertEqual(run(["scan", "--dir", path, "--rules", self.rules, "--now", NOW])[0], 2)

    def test_custom_log_path(self):
        write(os.path.join(self.drop, "LTH01_20261114T080000Z_0001.csv"), GOOD)
        log = os.path.join(self.tmp, "logs", "a.log")
        run(["scan", "--dir", self.drop, "--rules", self.rules, "--now", NOW, "--log", log])
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"time":"2026-11-15T00:00:00Z","file":"LTH01_20261114T080000Z_0001.csv",'
                                            '"action":"accepted","rule":"","message":"ok"}\n')
        self.assertFalse(os.path.exists(os.path.join(self.drop, "alerts.log")))


class CheckCommand(CliBase):
    def stamp_name(self, seq):
        import datetime as dt
        return "LTH01_%s_%04d.csv" % (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"), seq)

    def test_check_ok_and_failure(self):
        good = write(os.path.join(self.tmp, self.stamp_name(1)), GOOD)
        self.assertEqual(run(["check", "--rules", self.rules, good]), (0, "OK\n", ""))
        empty = write(os.path.join(self.tmp, self.stamp_name(2)), b"")
        code, out, _err = run(["check", "--rules", self.rules, empty])
        self.assertEqual((code, out), (1, "FILE001 file is empty (0 bytes)\n"))

    def test_check_moves_nothing(self):
        path = write(os.path.join(self.tmp, self.stamp_name(3)), b"")
        run(["check", "--rules", self.rules, path])
        self.assertTrue(os.path.exists(path))
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(["rules", "drop", os.path.basename(path)]))

    def test_check_input_errors(self):
        self.assertEqual(run(["check", "--rules", self.rules])[0], 2)
        self.assertEqual(run(["check", "--rules", self.rules, os.path.join(self.tmp, "none.csv")])[0], 2)
        self.assertEqual(run(["check", "--rules", self.rules, "a", "b"])[0], 2)
        self.assertEqual(run(["check", "x.csv"])[0], 2)
        self.assertEqual(run(["check", self.stamp_name(4), "--rules", self.rules])[0], 2)  # options after FILE

    def test_check_directory_is_an_error(self):
        self.assertEqual(run(["check", "--rules", self.rules, self.drop])[0], 2)


class WatchCommand(CliBase):
    def test_watch_usage_errors(self):
        base = ["watch", "--dir", self.drop, "--rules", self.rules]
        self.assertEqual(run(base + ["--interval", "0s"])[0], 2)
        self.assertEqual(run(base + ["--interval", "x"])[0], 2)
        self.assertEqual(run(["watch", "--rules", self.rules])[0], 2)

    def test_watch_reads_a_file_on_the_second_pass(self):
        import datetime as dt
        name = "LTH01_%s_0001.csv" % dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        write(os.path.join(self.drop, name), GOOD)
        out, err, sleeps = io.StringIO(), io.StringIO(), []
        code = cli.run_watch(["--dir", self.drop, "--rules", self.rules, "--interval", "1s"], out, err,
                             max_passes=3, sleep=sleeps.append)
        self.assertEqual(code, 0)
        self.assertEqual(sleeps, [1.0, 1.0])
        # Pass 1 skips the new file. Pass 2 sees the same state and accepts it. Pass 3 has nothing to print.
        self.assertEqual(out.getvalue(), "scanned 0, accepted 0, quarantined 0, skipped 1\n"
                                         "scanned 1, accepted 1, quarantined 0, skipped 0\n")
        self.assertTrue(os.path.exists(os.path.join(self.drop, "accepted", name)))
