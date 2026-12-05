"""Command line: scan, watch, check, version and demo."""
import datetime as dt
import os
import shutil
import signal
import sys
import tempfile
import time

from . import VERSION, goish, rules as rules_mod
from .check import check_file
from .drop import Options, scan
from .webhook import DEFAULT_TIMEOUT, Webhook

USAGE = """usage:
  file-drop-watcher scan  --dir D --rules R.json [--now RFC3339] [--log PATH]
                          [--recursive] [--webhook URL] [--webhook-timeout 5s]
  file-drop-watcher watch --dir D --rules R.json [--interval 5s]
                          [--recursive] [--webhook URL] [--webhook-timeout 5s]
  file-drop-watcher check --rules R.json FILE
  file-drop-watcher version
  file-drop-watcher demo [--v2]
"""

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
DEMO_NOW = "2026-11-15T00:00:00Z"


class UsageError(Exception):
    """A bad option or argument."""


_BOOL_TRUE = ("1", "t", "T", "true", "TRUE", "True")
_BOOL_FALSE = ("0", "f", "F", "false", "FALSE", "False")


def parse_flags(args, spec):
    """Parse options like the Go flag package. spec maps a name to "str", "bool" or "dur".

    Parsing stops at the first argument that is not an option. Return (values, rest).
    """
    values = {}
    i = 0
    while i < len(args):
        s = args[i]
        if len(s) < 2 or s[0] != "-":
            break
        i += 1
        dashes = 2 if s[1] == "-" else 1
        if len(s) == dashes:  # "--" ends the options
            break
        name = s[dashes:]
        if name[0] in "-=":
            raise UsageError("bad flag syntax: " + s)
        name, eq, value = name.partition("=")
        if name not in spec:
            raise UsageError("flag provided but not defined: -" + name)
        kind = spec[name]
        if kind == "bool":
            if not eq:
                values[name] = True
            elif value in _BOOL_TRUE:
                values[name] = True
            elif value in _BOOL_FALSE:
                values[name] = False
            else:
                raise UsageError("invalid boolean value for -" + name)
            continue
        if not eq:
            if i >= len(args):
                raise UsageError("flag needs an argument: -" + name)
            value = args[i]
            i += 1
        if kind == "dur":
            try:
                values[name] = goish.parse_duration(value)
            except ValueError as exc:
                raise UsageError(str(exc))
        else:
            values[name] = value
    return values, args[i:]


def run(args, out, errw):
    """Run one command and return the exit code."""
    if not args:
        errw.write(USAGE)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "version":
        out.write("file-drop-watcher " + VERSION + "\n")
        return 0
    handlers = {"scan": run_scan, "watch": run_watch, "check": run_check, "demo": run_demo}
    if cmd in handlers:
        return handlers[cmd](rest, out, errw)
    errw.write("unknown command %s\n" % goish.quote(cmd))
    errw.write(USAGE)
    return 2


def _pass_spec():
    return {"recursive": "bool", "webhook": "str", "webhook-timeout": "dur"}


def _webhook(values):
    """The webhook settings, or None when --webhook is not set."""
    url = values.get("webhook", "")
    if url == "":
        return None
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url)
        host = parts.netloc
    except ValueError:
        parts, host = None, ""
    if parts is None or parts.scheme not in ("http", "https") or host == "":
        raise ValueError("--webhook must be an http or https URL")
    timeout = values.get("webhook-timeout", DEFAULT_TIMEOUT)
    if timeout <= 0:
        raise ValueError("--webhook-timeout must be more than 0")
    return Webhook(url, timeout, os.environ.get("FDW_WEBHOOK_SECRET", ""))


def _parse_or_usage(args, spec, errw):
    try:
        return parse_flags(args, spec)
    except UsageError as exc:
        errw.write("%s\n" % exc)
        errw.write(USAGE)
        return None


def run_scan(args, out, errw):
    spec = {"dir": "str", "rules": "str", "now": "str", "log": "str", **_pass_spec()}
    parsed = _parse_or_usage(args, spec, errw)
    if parsed is None:
        return 2
    v, rest = parsed
    if rest or not v.get("dir") or not v.get("rules"):
        errw.write(USAGE)
        return 2
    try:
        hook = _webhook(v)
    except ValueError as exc:
        errw.write("error: %s\n" % exc)
        return 2
    now = dt.datetime.now(dt.timezone.utc)
    if v.get("now"):
        try:
            now = goish.parse_rfc3339(v["now"])
        except ValueError as exc:
            errw.write("error: bad --now: %s\n" % exc)
            return 2
    try:
        r = rules_mod.load(v["rules"])
    except rules_mod.RulesError as exc:
        errw.write("error: %s\n" % exc)
        return 2
    summary, err = scan(Options(dir=v["dir"], rules=r, now=now, log_path=v.get("log", ""),
                                recursive=v.get("recursive", False), webhook=hook, errw=errw))
    out.write(str(summary))
    if err is not None:
        errw.write("error: %s\n" % err)
        return 2
    return summary.exit_code()


def run_watch(args, out, errw, max_passes=None, sleep=time.sleep):
    """Repeat scan until interrupted. max_passes is for tests only."""
    spec = {"dir": "str", "rules": "str", "interval": "dur", **_pass_spec()}
    parsed = _parse_or_usage(args, spec, errw)
    if parsed is None:
        return 2
    v, rest = parsed
    interval = v.get("interval", 5.0)
    if rest or not v.get("dir") or not v.get("rules") or interval <= 0:
        errw.write(USAGE)
        return 2
    try:
        hook = _webhook(v)
    except ValueError as exc:
        errw.write("error: %s\n" % exc)
        return 2
    try:
        r = rules_mod.load(v["rules"])
    except rules_mod.RulesError as exc:
        errw.write("error: %s\n" % exc)
        return 2

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, stop)
    except ValueError:
        pass  # not the main thread
    prev = {}
    passes = 0
    try:
        while max_passes is None or passes < max_passes:
            passes += 1
            summary, err = scan(Options(dir=v["dir"], rules=r, now=dt.datetime.now(dt.timezone.utc), prev=prev,
                                        recursive=v.get("recursive", False), webhook=hook, errw=errw))
            if summary.scanned + summary.skipped > 0:
                out.write(str(summary))
            if err is not None:
                errw.write("error: %s\n" % err)
            if max_passes is None or passes < max_passes:
                sleep(interval)
    except KeyboardInterrupt:
        pass
    return 0


def run_check(args, out, errw):
    parsed = _parse_or_usage(args, {"rules": "str"}, errw)
    if parsed is None:
        return 2
    v, rest = parsed
    if len(rest) != 1 or not v.get("rules"):
        errw.write(USAGE)
        return 2
    try:
        r = rules_mod.load(v["rules"])
        res = check_file(r, rest[0], dt.datetime.now(dt.timezone.utc), None)
    except (rules_mod.RulesError, OSError) as exc:
        errw.write("error: %s\n" % exc)
        return 2
    if not res.failures:
        out.write("OK\n")
        return 0
    for f in res.failures:
        out.write("%s %s\n" % (f.rule, f.message))
    return 1


def run_demo(args, out, errw):
    """Scan a temporary copy of the sample folder and print the summary. Always exits 0."""
    if args not in ([], ["--v2"]):
        errw.write(USAGE)
        return 2
    v2 = args == ["--v2"]
    sample = "drop_v2" if v2 else "drop"
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, sample)
        shutil.copytree(os.path.join(SAMPLES, sample), target)
        scan_args = ["--dir", target, "--rules", os.path.join(SAMPLES, "rules_v2.json" if v2 else "rules.json"),
                     "--now", DEMO_NOW]
        if v2:
            scan_args.append("--recursive")
        code = run_scan(scan_args, out, errw)
    out.write("exit code: %d\n" % code)
    return 0
