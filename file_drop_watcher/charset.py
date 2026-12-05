"""Decode ISO-8859-1 and windows-1252 bytes."""

# Unicode values for the bytes 0x80 to 0x9F of windows-1252 (Unicode mapping file CP1252.TXT).
# Zero marks an undefined byte.
CP1252_HIGH = (
    0x20AC, 0, 0x201A, 0x0192, 0x201E, 0x2026, 0x2020, 0x2021,
    0x02C6, 0x2030, 0x0160, 0x2039, 0x0152, 0, 0x017D, 0,
    0, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2013, 0x2014,
    0x02DC, 0x2122, 0x0161, 0x203A, 0x0153, 0, 0x017E, 0x0178,
)


class CharsetError(Exception):
    """The label is not supported, or the bytes hold an undefined value."""


def decode_8bit(label, data):
    """Decode ISO-8859-1 or windows-1252 bytes to str."""
    name = label.lower()
    if name not in ("iso-8859-1", "windows-1252"):
        raise CharsetError("unsupported encoding " + label)
    if name == "iso-8859-1":
        return data.decode("latin-1")
    out = []
    for b in data:
        if 0x80 <= b <= 0x9F:
            code = CP1252_HIGH[b - 0x80]
            if code == 0:
                raise CharsetError("undefined byte 0x%02X" % b)
            out.append(chr(code))
        else:
            out.append(chr(b))
    return "".join(out)
