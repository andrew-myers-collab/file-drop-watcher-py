# file-drop-watcher-py

[![ci](https://github.com/andrew-myers-collab/file-drop-watcher-py/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/file-drop-watcher-py/actions/workflows/ci.yml)

Machines write output files (CSV, JSON, XML) into shared folders, and one bad file can break a downstream load. `file-drop-watcher-py` polls a folder, checks each file name and content against a rules file, moves good files to `accepted/`, moves bad files to `quarantine/` with a reason file, and writes one alert line per problem. It is a Python port of `file-drop-watcher` (written in Go), with the same rule IDs, messages, sort order and exit codes, so the two implementations can be compared. It uses only the Python standard library.

## Quick start

Needs Python 3.12 or later. No install step.

```
python -m file_drop_watcher demo          # scans a temporary copy of samples/drop
python -m file_drop_watcher demo --v2     # BOM, Latin-1 and windows-1252 XML, sub-folders
python -m unittest discover -s tests -t . # tests
```

The demo copies the sample folder, so `samples/drop` stays unchanged. To scan a folder for real (this moves the files):

```
python -m file_drop_watcher scan --dir samples/drop --rules samples/rules.json --now 2026-11-15T00:00:00Z
```

Commands (the same as the original, plus `demo`):

| Command | What it does |
| --- | --- |
| `scan --dir D --rules R.json [--now RFC3339] [--log PATH] [--recursive] [--webhook URL] [--webhook-timeout 5s]` | One pass. Default log is `D/alerts.log`. Prints the summary. Exit 0 if no file was quarantined, 1 if at least one was, 2 on a usage or rules error. |
| `watch --dir D --rules R.json [--interval 5s] [--recursive] [--webhook URL] [--webhook-timeout 5s]` | Repeats `scan` until interrupted. Exit 2 on a usage error only. |
| `check --rules R.json FILE` | Prints `OK` or one `ID message` line per failure. Moves nothing. Exit 0, 1 or 2 as for `scan`. |
| `version` | Prints `file-drop-watcher 0.1.0`. |
| `demo [--v2]` | Scans a temporary copy of `samples/drop` (or `samples/drop_v2` with `--recursive`) and prints the summary and `exit code: N`. Always exits 0. |

Options follow the Go `flag` style: `--dir X`, `-dir X` and `--dir=X` all work. `check` uses the system clock for the name-time rules and does not test DUP001.

## Rules

The tool runs every check on a file and reports every failure. FILE rules stop the content checks. A file shows at most one failure per rule ID. Output is sorted by file, then rule ID.

| ID | Fires when |
| --- | --- |
| FILE001 | File size is 0 bytes. |
| FILE002 | File size is more than `max_bytes`. |
| FILE003 | Extension is not csv, json or xml. NAME001 also fires. |
| NAME001 | Base name does not match `name_pattern`, or the time in the name is not a real date. |
| NAME002 | Time in the name is more than `max_future_minutes` after the current time. |
| NAME003 | Time in the name is more than `max_age_days` before the current time. |
| DUP001 | Content hash (SHA-256) equals a file already in `accepted/` or seen earlier in this pass. The first copy is kept. |
| CSV001 | Header row differs from the rule column names (same names, same order). A UTF-8 byte order mark makes this rule fire unless `allow_bom` is true. |
| CSV002 | A data row has a different column count than the header, or the CSV is malformed. |
| CSV003 | A cell fails its type. Only the first bad cell is reported, as `row N col NAME`. |
| CSV004 | Fewer than `min_rows` data rows. |
| JSON001 | Content is not valid JSON, or the top level is not an object. |
| JSON002 | A required field is missing. |
| JSON003 | A field has the wrong type, or a datetime string is not RFC 3339. |
| XML001 | Content is not well-formed, or the declared encoding is not UTF-8 and not in `xml.encodings`, or a windows-1252 file holds an undefined byte. |
| XML002 | Root element name differs from `root`. |
| XML003 | A required child element is missing. |
| XML004 | Child element text fails its type. Nested text counts as the child text. |

Types: `string` (not empty), `int`, `float` (not NaN or Inf), `datetime` (RFC 3339). Zero for `max_bytes` or `max_age_days` turns that limit off. Negative limits are a rules error. See `samples/rules.json` and `samples/rules_v2.json` for the rules file format. The optional keys `allow_bom` and `xml.encodings` (ISO-8859-1, windows-1252) work as in the original. `--recursive` walks sub-folders in name order and skips `accepted/`, `quarantine/`, folders that start with `.` and symbolic links. `--webhook` sends one JSON POST after a pass that quarantines a file, signed with HMAC-SHA256 in `X-Signature-256` when the environment variable `FDW_WEBHOOK_SECRET` is set. A webhook failure never changes the exit code.

Alert log line (JSON lines, one per failed rule; an accepted file writes one line with rule `""`):

```
{"time":"2026-11-15T00:00:00Z","file":"LTH01_20261116T080000Z_0103.csv","action":"quarantined","rule":"NAME002","message":"time in name is more than 5 minutes in the future"}
```

Each quarantined file gets `quarantine/<file>.reason.json` with the file name, SHA-256 and the list of failures.

## Sample output

Real output of `python -m file_drop_watcher demo`:

```
scanned 29, accepted 12, quarantined 17, skipped 0
CSV001   1
CSV002   1
CSV003   1
CSV004   1
DUP001   1
FILE001  1
FILE002  1
JSON001  1
JSON002  1
JSON003  1
NAME001  1
NAME002  1
NAME003  1
XML001   1
XML002   1
XML003   1
XML004   1
exit code: 1
```

`python -m file_drop_watcher demo --v2` prints `scanned 8, accepted 5, quarantined 3, skipped 0`, then `DUP001   1` and `XML001   2`, then `exit code: 1`.

## Tests

```
python -m unittest discover -s tests -t .
```

The tests cover the three golden cases (`golden/`), each rule ID (fires and does not fire), the rules file, the command line (exit codes for missing files, empty files, bad values and wrong options), the scan (moves, log, duplicates, recursion, stable-size test), the webhook (against a local server) and the demo. The golden values come from the committed outputs of the original, not from a run of it. See `golden/README.md`.

## Design notes

- Same behavior, Python idiom. The original splits the work in three Go packages. The port has one module per concern: `rules`, `check`, `csvparse`, `xmlcheck`, `charset`, `drop`, `webhook`, `cli`.
- Polling, not OS events, and a stable-size check before a file is read. `scan` looks twice, 200 ms apart. `watch` compares with the previous poll.
- Files are only moved, never deleted. The tool tries `os.rename` first and copies then removes if the rename fails.
- Standard library only. `csv`, `json` and `xml` of Python do not behave like the Go packages in the edge cases that the rules depend on, so the CSV reader is a small copy of the Go reader rules (strict quotes, blank lines skipped, any field count), JSON numbers are kept as text for the `int` and `float` checks, and the XML check uses expat for well-formedness and maps its errors to the messages of the original.
- `goish.py` holds the small helpers that give Go results: `%q` quoting, base 10 `int` and finite `float` parsing, RFC 3339 times, Go durations and Go-style JSON escaping (`<`, `>`, `&` in the reason file and the webhook body).
- The rules file is the only source of schema. The tool does not guess from content.

## Differences from the original

- The text after the fixed prefix of a CSV002 (malformed CSV) message was written from the Go source (line and column rules). It was not compared with a run of the original. The text after `not valid JSON: ` (JSON001) and after `not well-formed: ` (XML001) comes from the Python parsers and can differ from Go for the same defect. The rule ID, the rule condition and all fixed messages are the same. For XML, the messages for a root count, text outside the root, an unexpected end of data, a mismatched end tag and the encoding errors copy the Go wording.
- Regular expressions: `name_pattern` uses the Python `re` syntax, the original uses Go RE2. The sample pattern works in both.
- XML: expat checks well-formedness, so a few documents differ at the edge (for example an undefined entity or a DOCTYPE with its own entities). A leading whitespace before the XML declaration is accepted, as in Go. A UTF-8 byte order mark without `allow_bom` gives XML001 (`text outside the root element`), as in Go.
- Not ported: `tools/gen_samples.py`, `tools/check_demo.py`, `tools/demo.sh` and the `Makefile`. The sample data is copied from the original; the demo is the `demo` command; the demo counts are checked by the tests and by the CI workflow.
- Added: the `demo` command (the original has a shell script for this).
- No HTML, SVG or web page output exists in the original, so nothing was left out for that reason.
- Windows: symbolic links need a privilege, so the test for them is skipped when they cannot be created.

## Limits

- No network share authentication, no OS file events, no XSD or JSON Schema engine, no email alerts, no Windows service.
- Without `--recursive`, only top-level files in the drop folder are read. The log file is always skipped.
- XML encodings other than UTF-8, ISO-8859-1 and windows-1252 fail with XML001. CSV and JSON files must be UTF-8.
- The webhook sends one try per pass, with no retry queue. A failed alert is in the log only.
- The rules file sets the limits. The tool checks files against the rules. It does not certify any process or record.

## References

- Python standard library: the CSV reader rules of the Go original, re-implemented in `csvparse.py`; `json`, `xml.parsers.expat`, `hashlib`, `hmac`, `re`.
- RFC 3339 (July 2002) for timestamps. RFC 4180 (October 2005) for CSV quoting.
- W3C XML 1.0, fifth edition (2008). The tool checks well-formedness only.
- The original project `file-drop-watcher` (Go) is the specification.

All data is synthetic.

## License

MIT. See [LICENSE](LICENSE).
