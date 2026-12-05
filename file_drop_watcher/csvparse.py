"""CSV reader with the same rules as the Go encoding/csv reader (comma, strict quotes, any field count)."""

BARE_QUOTE = 'bare " in non-quoted-field'
BAD_QUOTE = 'extraneous or missing " in quoted-field'


class CsvError(Exception):
    """The CSV text is malformed. The message has the line and column."""


def _len_nl(line):
    return 1 if line.endswith(b"\n") else 0


def _fail(start_line, line, col, text):
    if start_line != line:
        raise CsvError("record on line %d; parse error on line %d, column %d: %s" % (start_line, line, col, text))
    raise CsvError("parse error on line %d, column %d: %s" % (line, col, text))


class _Lines:
    """Hands out lines with the newline kept. Counts lines like the Go reader."""

    def __init__(self, data):
        self.data = data
        self.idx = 0
        self.num = 0

    def read(self):
        """Return (line, at_end). at_end is true only when no data was left."""
        self.num += 1
        data = self.data
        if self.idx >= len(data):
            return b"", True
        j = data.find(b"\n", self.idx)
        if j < 0:
            line = data[self.idx:]
            self.idx = len(data)
            if line.endswith(b"\r"):
                line = line[:-1]
            return line, False
        line = data[self.idx:j + 1]
        self.idx = j + 1
        if len(line) >= 2 and line[-2:-1] == b"\r":
            line = line[:-2] + b"\n"
        return line, False


def _record(lines):
    """Read one record. Return a list of bytes fields, or None at the end of the data."""
    while True:
        line, at_end = lines.read()
        if at_end:
            return None
        if len(line) != _len_nl(line):
            break  # a blank line is skipped
    rec_line = lines.num
    pos_line, col = lines.num, 1
    fields = []
    while True:
        if line[:1] != b'"':
            i = line.find(b",")
            fld = line[:i] if i >= 0 else line[:len(line) - _len_nl(line)]
            j = fld.find(b'"')
            if j >= 0:
                _fail(rec_line, lines.num, col + j, BARE_QUOTE)
            fields.append(fld)
            if i < 0:
                return fields
            line = line[i + 1:]
            col += i + 1
            continue
        line = line[1:]
        col += 1
        buf = bytearray()
        while True:
            i = line.find(b'"')
            if i >= 0:
                buf += line[:i]
                line = line[i + 1:]
                col += i + 1
                nxt = line[:1]
                if nxt == b'"':
                    buf += b'"'
                    line = line[1:]
                    col += 1
                elif nxt == b",":
                    line = line[1:]
                    col += 1
                    fields.append(bytes(buf))
                    break  # next field
                elif _len_nl(line) == len(line):
                    fields.append(bytes(buf))
                    return fields
                else:
                    _fail(rec_line, lines.num, col - 1, BAD_QUOTE)
            elif len(line) > 0:
                buf += line
                col += len(line)
                line, _ = lines.read()
                if len(line) > 0:
                    pos_line += 1
                    col = 1
            else:
                _fail(rec_line, pos_line, col, BAD_QUOTE)


def read_all(data):
    """Return all records as lists of str. Raise CsvError when the text is malformed."""
    lines = _Lines(data)
    out = []
    while True:
        rec = _record(lines)
        if rec is None:
            return out
        out.append([f.decode("utf-8", "replace") for f in rec])
