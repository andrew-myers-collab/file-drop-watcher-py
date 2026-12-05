"""Scan a drop folder, move files and write the alert log."""
import os
import shutil
import sys
import time
from dataclasses import dataclass, field

from . import goish
from .check import check_file, hash_file

STABLE_WAIT = 0.2  # seconds between the two looks in scan mode


@dataclass
class Options:
    dir: str
    rules: object
    now: object  # aware datetime, used for the name rules and the log time
    log_path: str = ""  # empty means DIR/alerts.log
    sleep: object = None  # waits between the two looks in scan mode; None means time.sleep
    prev: object = None  # a dict selects watch mode; scan refills it with the files it skipped
    recursive: bool = False
    webhook: object = None
    errw: object = None


@dataclass
class Summary:
    scanned: int = 0
    accepted: int = 0
    quarantined: int = 0
    skipped: int = 0
    rules: dict = field(default_factory=dict)  # rule ID to number of failures

    def __str__(self):
        lines = ["scanned %d, accepted %d, quarantined %d, skipped %d\n"
                 % (self.scanned, self.accepted, self.quarantined, self.skipped)]
        for rule in sorted(self.rules):
            lines.append("%-7s  %d\n" % (rule, self.rules[rule]))
        return "".join(lines)

    def exit_code(self):
        """0 when no file was quarantined, 1 otherwise."""
        return 1 if self.quarantined > 0 else 0


def _state(st):
    return (st.st_size, st.st_mtime_ns)


def _list_files(directory, log_path, recursive):
    """Return the regular file names in scan order and their states.

    Names are paths relative to directory with "/" separators. The log file is left out.
    The walk visits the entries of each folder in name order.
    """
    abs_log = os.path.abspath(log_path)
    names, states = [], {}
    skip = {os.path.join(directory, "accepted"), os.path.join(directory, "quarantine")}

    def visit(folder, prefix):
        with os.scandir(folder) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            path = os.path.join(folder, e.name)
            if recursive and e.is_dir(follow_symlinks=False):
                if path in skip or e.name.startswith("."):
                    continue
                visit(path, prefix + e.name + "/")
                continue
            if not e.is_file(follow_symlinks=False) or os.path.abspath(path) == abs_log:
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            names.append(prefix + e.name)
            states[prefix + e.name] = _state(st)

    visit(directory, "")
    return names, states


def _hash_dir(directory, recursive):
    """Content hashes of the files in directory (and its sub-folders when recursive)."""
    seen = set()
    if recursive:
        for root, _dirs, files in os.walk(directory):
            for name in files:
                path = os.path.join(root, name)
                if os.path.isfile(path) and not os.path.islink(path):
                    seen.add(hash_file(path))
        return seen
    for e in os.scandir(directory):
        if e.is_file(follow_symlinks=False):
            seen.add(hash_file(e.path))
    return seen


def _unique_name(directory, name):
    """name, or name.1, name.2 and so on when the name is taken."""
    p, i = name, 0
    while os.path.lexists(os.path.join(directory, p.replace("/", os.sep))):
        i += 1
        p = "%s.%d" % (name, i)
    return p


def _move(src, directory, name):
    """Put src in directory. Try a rename, then copy and remove. A name with "/" keeps its sub-folder."""
    dst = os.path.join(directory, _unique_name(directory, name).replace("/", os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.rename(src, dst)
        return dst
    except OSError:
        pass
    try:
        with open(src, "rb") as fin, open(dst, "xb") as fout:
            shutil.copyfileobj(fin, fout)
    except OSError:
        if os.path.exists(dst):
            os.remove(dst)  # remove the partial copy
        raise
    os.remove(src)
    return dst


def _find_stable(o, names, first):
    """The names whose state did not change."""
    stable = set()
    if o.prev is not None:
        prev = dict(o.prev)
        o.prev.clear()
        for n in names:
            if n in prev and prev[n] == first[n]:
                stable.add(n)
            else:
                o.prev[n] = first[n]
        return stable
    (o.sleep or time.sleep)(STABLE_WAIT)
    for n in names:
        try:
            st = os.lstat(os.path.join(o.dir, n.replace("/", os.sep)))
        except OSError:
            continue
        if first[n] == _state(st):
            stable.add(n)
    return stable


def scan(o):
    """Run one pass. Return (summary, first error or None). A file with an error is skipped."""
    summary = Summary()
    acc_dir = os.path.join(o.dir, "accepted")
    quar_dir = os.path.join(o.dir, "quarantine")
    try:
        os.makedirs(acc_dir, exist_ok=True)
        os.makedirs(quar_dir, exist_ok=True)
        log_path = o.log_path or os.path.join(o.dir, "alerts.log")
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        log_file = open(log_path, "a", encoding="utf-8", newline="\n")
    except OSError as exc:
        return summary, exc
    try:
        return _scan_open(o, summary, acc_dir, quar_dir, log_path, log_file)
    finally:
        log_file.close()


def _scan_open(o, summary, acc_dir, quar_dir, log_path, log_file):
    stamp = o.now.astimezone(_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")

    def write_log(file, action, rule, msg):
        line = {"time": stamp, "file": file, "action": action, "rule": rule, "message": msg}
        log_file.write(goish.dumps(line, escape_html=False) + "\n")

    try:
        names, first = _list_files(o.dir, log_path, o.recursive)
        stable = _find_stable(o, names, first)
        seen = _hash_dir(acc_dir, o.recursive)
    except OSError as exc:
        return summary, exc

    first_err = [None]

    def fail(exc):
        if first_err[0] is None:
            first_err[0] = exc

    hook_fails = []
    for name in names:
        if name not in stable:
            summary.skipped += 1
            continue
        src = os.path.join(o.dir, name.replace("/", os.sep))
        try:
            res = check_file(o.rules, src, o.now, seen)
        except OSError as exc:
            fail(exc)
            summary.skipped += 1
            continue
        seen.add(res.sha256)

        if not res.failures:
            try:
                _move(src, acc_dir, name)
            except OSError as exc:
                fail(exc)
                summary.skipped += 1
                continue
            summary.scanned += 1
            summary.accepted += 1
            _try(write_log, fail, name, "accepted", "", "ok")
            continue

        try:
            dst = _move(src, quar_dir, name)
        except OSError as exc:
            fail(exc)
            summary.skipped += 1
            continue
        summary.scanned += 1
        summary.quarantined += 1
        sidecar = {"file": name, "sha256": res.sha256, "failures": [f.as_dict() for f in res.failures]}
        try:
            with open(dst + ".reason.json", "w", encoding="utf-8", newline="\n") as handle:
                handle.write(goish.dumps(sidecar, indent=2) + "\n")
        except OSError as exc:
            fail(exc)
        for f in res.failures:
            hook_fails.append((name, f.rule, f.message))
            summary.rules[f.rule] = summary.rules.get(f.rule, 0) + 1
            _try(write_log, fail, name, "quarantined", f.rule, f.message)

    # A webhook failure is reported but does not change the result.
    if o.webhook is not None and summary.quarantined > 0:
        try:
            o.webhook.send(stamp, o.dir, summary, hook_fails)
        except RuntimeError as exc:
            print("webhook: %s" % exc, file=o.errw or sys.stderr)
            _try(write_log, fail, "", "webhook-failed", "", str(exc))
    return summary, first_err[0]


def _try(func, fail, *args):
    try:
        func(*args)
    except OSError as exc:
        fail(exc)


def _utc():
    import datetime as dt
    return dt.timezone.utc
