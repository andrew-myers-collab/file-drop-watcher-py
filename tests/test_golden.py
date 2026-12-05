"""Golden tests: the port output equals the values taken from the original repository."""
import io
import json
import os
import shutil
import unittest

from file_drop_watcher import cli
from tests.helpers import ROOT, TempDirMixin


def load(case):
    base = os.path.join(ROOT, "golden", case)
    with open(os.path.join(base, "case.json"), encoding="utf-8") as handle:
        spec = json.load(handle)
    with open(os.path.join(base, "expected.json"), encoding="utf-8") as handle:
        return spec, json.load(handle)


def read_log(folder):
    with open(os.path.join(folder, "alerts.log"), encoding="utf-8") as handle:
        return handle.read().splitlines()


class GoldenBase(TempDirMixin):
    case = ""

    def run_case(self):
        spec, expected = load(self.case)
        src = os.path.join(ROOT, spec["dir"])
        target = os.path.join(self.tmp, "drop")
        include = spec.get("include")
        if include is None:
            shutil.copytree(src, target)
        else:
            os.makedirs(target)
            for name in include:
                shutil.copy(os.path.join(src, name), target)
        args = ["scan", "--dir", target, "--rules", os.path.join(ROOT, spec["rules"]), "--now", spec["now"]]
        if spec["recursive"]:
            args.append("--recursive")
        out, err = io.StringIO(), io.StringIO()
        code = cli.run(args, out, err)
        return expected, target, code, out.getvalue(), err.getvalue()

    def check_common(self):
        expected, target, code, out, err = self.run_case()
        self.assertEqual(err, "")
        self.assertEqual(code, expected["exit_code"])
        rules = {}
        for line in out.splitlines()[1:]:
            rule, count = line.split()
            rules[rule] = int(count)
        self.assertEqual(rules, expected["rules"])
        head = expected.get("summary_head", expected.get("summary"))
        self.assertTrue(out.startswith(head), out)
        accepted = []
        for root, _dirs, files in os.walk(os.path.join(target, "accepted")):
            for name in files:
                rel = os.path.relpath(os.path.join(root, name), os.path.join(target, "accepted"))
                accepted.append(rel.replace(os.sep, "/"))
        self.assertEqual(sorted(accepted), expected["accepted"])
        quarantined = {}
        for line in read_log(target):
            entry = json.loads(line)
            if entry["action"] == "quarantined":
                quarantined.setdefault(entry["file"], []).append([entry["rule"], entry["message"]])
        want_rules = {k: [x if isinstance(x, str) else x[0] for x in v] for k, v in expected["quarantined"].items()}
        self.assertEqual({k: [r for r, _ in v] for k, v in quarantined.items()}, want_rules)
        for name, items in expected["quarantined"].items():
            for item, got in zip(items, quarantined[name]):
                if not isinstance(item, str):
                    self.assertEqual(item, got)
        return expected, target


class GoldenClean(GoldenBase, unittest.TestCase):
    case = "clean"

    def test_clean_case(self):
        self.check_common()


class GoldenDefects(GoldenBase, unittest.TestCase):
    case = "defects"

    def test_defects_case(self):
        expected, target = self.check_common()
        lines = read_log(target)
        for line in expected["log_lines"]:
            self.assertIn(line, lines)

    def test_reason_files(self):
        _expected, target = self.check_common()
        with open(os.path.join(target, "quarantine", "LTH01_20261116T080000Z_0103.csv.reason.json"),
                  encoding="utf-8") as handle:
            reason = json.load(handle)
        self.assertEqual(list(reason), ["file", "sha256", "failures"])
        self.assertEqual(reason["failures"], [
            {"rule": "NAME002", "message": "time in name is more than 5 minutes in the future"}])
        self.assertEqual(len(reason["sha256"]), 64)


class GoldenEdge(GoldenBase, unittest.TestCase):
    case = "edge"

    def test_edge_case(self):
        self.check_common()

    def test_sub_folder_kept(self):
        _expected, target = self.check_common()
        self.assertTrue(os.path.isfile(os.path.join(target, "accepted", "line1", "MIL02_20261114T140000Z_0207.csv")))
        self.assertTrue(os.path.isfile(os.path.join(target, ".archive", "PRS03_20261114T160000Z_0209.csv")))


class DemoCheck(unittest.TestCase):
    def test_demo_matches_expected_counts(self):
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(cli.run(["demo"], out, err), 0)
        text = out.getvalue()
        self.assertTrue(text.startswith("scanned 29, accepted 12, quarantined 17, skipped 0\n"))
        self.assertTrue(text.endswith("XML004   1\nexit code: 1\n"))

    def test_demo_v2(self):
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(cli.run(["demo", "--v2"], out, err), 0)
        self.assertEqual(out.getvalue(),
                         "scanned 8, accepted 5, quarantined 3, skipped 0\nDUP001   1\nXML001   2\nexit code: 1\n")

    def test_demo_leaves_samples_unchanged(self):
        before = sorted(os.listdir(os.path.join(ROOT, "samples", "drop")))
        cli.run(["demo"], io.StringIO(), io.StringIO())
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "samples", "drop"))), before)

    def test_demo_bad_option(self):
        self.assertEqual(cli.run(["demo", "--x"], io.StringIO(), io.StringIO()), 2)
