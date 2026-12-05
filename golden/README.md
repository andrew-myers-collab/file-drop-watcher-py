# Golden cases

The Go original could not run on the build machine (Windows blocked the compiled program, see its README).
So these files do not come from a run of the original. They come from what the original commits:

- `samples/expected.json` and `samples/expected_v2.json` of the original: counts per rule, accepted, quarantined.
- The comments of the original sample generator `tools/gen_samples.py`: the one rule that each planted file breaks.
- The original README: the summary lines, the alert log line for `LTH01_20261116T080000Z_0103.csv`, and the XML001
  messages `undefined byte 0x81` and `unsupported encoding <name>`.

No expected value was invented. The port output must equal these values.

| Case | Input | Content |
| --- | --- | --- |
| `clean` | 12 files of `samples/drop` named in `case.json` | all accepted, exit 0 |
| `defects` | all 29 files of `samples/drop` | 17 files, one rule each, exit 1 |
| `edge` | `samples/drop_v2`, with `--recursive` | BOM, Latin-1 and windows-1252 XML, sub-folders, exit 1 |

`case.json` holds the scan inputs. `expected.json` holds the expected result. The inputs are in `samples/`,
to keep one copy of the 1.1 MB file that the FILE002 case needs.
