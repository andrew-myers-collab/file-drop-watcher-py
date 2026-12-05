"""XML001 to XML004. Uses the expat parser of the standard library."""
from xml.parsers import expat

from .charset import CharsetError, decode_8bit

BOM = b"\xef\xbb\xbf"
_XML_WHITESPACE = b" \t\r\n"
_CODES = expat.errors.codes
_NO_ELEMENTS = _CODES[expat.errors.XML_ERROR_NO_ELEMENTS]
_SYNTAX = _CODES[expat.errors.XML_ERROR_SYNTAX]
_INVALID_TOKEN = _CODES[expat.errors.XML_ERROR_INVALID_TOKEN]
_JUNK = _CODES[expat.errors.XML_ERROR_JUNK_AFTER_DOC_ELEMENT]
_MISMATCH = _CODES[expat.errors.XML_ERROR_TAG_MISMATCH]


class XmlProblem(Exception):
    """The XML is not well-formed. The message goes into XML001 after the prefix."""


class _State:
    def __init__(self):
        self.depth = 0
        self.roots = 0
        self.root_name = ""
        self.cur = ""
        self.stack = []
        self.chars = []
        self.texts = {}
        self.started = False


def _local(name):
    """Drop a namespace prefix: the part before the first colon."""
    i = name.find(":")
    return name[i + 1:] if 0 < i < len(name) - 1 else name


def _proc_inst(param, text):
    """Return the quoted value of param in an XML declaration, or an empty string."""
    param += "="
    i = text.find(param)
    if i < 0:
        return ""
    v = text[i + len(param):]
    if not v or v[0] not in "'\"":
        return ""
    j = v.find(v[0], 1)
    return "" if j < 0 else v[1:j]


def _declaration(data, encodings):
    """Handle the XML declaration. Return the data as UTF-8 bytes."""
    if not data.startswith(b"<?xml"):
        return data
    end = data.find(b"?>")
    if end < 0:
        return data
    content = data[5:end].decode("latin-1")
    version = _proc_inst("version", content)
    if version not in ("", "1.0"):
        raise XmlProblem("xml: unsupported version: " + version)
    label = _proc_inst("encoding", content)
    if label == "" or label.lower() == "utf-8":
        return data
    if not encodings:
        raise XmlProblem('xml: encoding "%s" declared but Decoder.CharsetReader is nil' % label)
    if label.lower() not in [e.lower() for e in encodings]:
        raise XmlProblem("unsupported encoding " + label)
    try:
        return decode_8bit(label, data).encode("utf-8")
    except CharsetError as exc:
        raise XmlProblem(str(exc))


def _parse(data, st):
    """Parse data once and fill st. Raise ExpatError when the data is not well-formed."""
    p = expat.ParserCreate(encoding="utf-8")

    def start(name, attrs):
        if st.depth == 0:
            st.roots += 1
            st.root_name = _local(name)
        if st.depth == 1:
            st.cur = _local(name)
            st.chars = []
        st.depth += 1
        st.started = True
        st.stack.append(_local(name))

    def end(name):
        st.depth -= 1
        st.stack.pop()
        if st.depth == 1 and st.cur not in st.texts:
            st.texts[st.cur] = "".join(st.chars).strip()

    def chars(text):
        if st.depth >= 2:
            st.chars.append(text)

    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    p.Parse(data, True)


def _offset(data, line, col):
    """Byte index of line (1-based) and column (0-based)."""
    idx = 0
    for _ in range(line - 1):
        idx = data.find(b"\n", idx) + 1
    return idx + col


def _count_roots(rest):
    """Count the root elements in rest, which starts after the first root element."""
    count = 0
    while rest.strip(_XML_WHITESPACE):
        st = _State()
        try:
            _parse(rest, st)
            return count + st.roots
        except expat.ExpatError as exc:
            if exc.code != _JUNK or st.roots == 0:
                return count + st.roots
            count += st.roots
            rest = rest[_offset(rest, exc.lineno, exc.offset):]
    return count


def _explain(exc, data, st):
    """Turn an expat error into the text for XML001."""
    line = data.count(b"\n") + 1
    at = _offset(data, exc.lineno, exc.offset)
    if exc.code == _NO_ELEMENTS:
        if st.depth == 0 and data.strip(_XML_WHITESPACE)[:1] not in (b"<", b""):
            return "text outside the root element"
        if st.depth == 0:
            return "%d root elements, expected 1" % st.roots
        return "XML syntax error on line %d: unexpected EOF" % line
    if exc.code == _JUNK:
        if data[at:at + 1] != b"<":
            return "text outside the root element"
        return "%d root elements, expected 1" % (1 + _count_roots(data[at:]))
    if (exc.code in (_SYNTAX, _INVALID_TOKEN) and not st.started
            and data.lstrip(_XML_WHITESPACE)[:1] not in (b"<", b"")):
        return "text outside the root element"
    if exc.code == _MISMATCH and st.stack:
        found = data[at:].split(b">", 1)[0].lstrip(b"<").lstrip(b"/").split()[0:1]
        name = found[0].decode("utf-8", "replace") if found else ""
        return "XML syntax error on line %d: element <%s> closed by </%s>" % (
            exc.lineno, st.stack[-1], _local(name))
    return "XML syntax error on line %d: %s" % (exc.lineno, expat.ErrorString(exc.code))


def read(data, encodings):
    """Return (root name, texts of the root children). Raise XmlProblem when not well-formed."""
    if data.startswith(BOM):
        raise XmlProblem("not well-formed: text outside the root element")
    data = data.lstrip(_XML_WHITESPACE)
    try:
        data = _declaration(data, encodings)
    except XmlProblem as exc:
        text = str(exc)
        # A charset error shows without the prefix. A declaration error shows with it.
        raise XmlProblem(text if text.startswith(("unsupported encoding", "undefined byte"))
                         else "not well-formed: " + text)
    st = _State()
    try:
        _parse(data, st)
    except expat.ExpatError as exc:
        raise XmlProblem("not well-formed: " + _explain(exc, data, st))
    if st.roots != 1:
        raise XmlProblem("not well-formed: %d root elements, expected 1" % st.roots)
    return st.root_name, st.texts
