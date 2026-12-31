"""A small, forgiving BibTeX reader (enough to find titles and open-access links)."""
import re

_ENTRY = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")


def _balanced(text, start, opener, closer):
    """Index of the closer matching the opener at text[start], or -1."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == opener and text[i - 1] != "\\":
            depth += 1
        elif text[i] == closer and text[i - 1] != "\\":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _value(body, i):
    while i < len(body) and body[i].isspace():
        i += 1
    if i >= len(body):
        return "", i
    if body[i] == "{":
        end = _balanced(body, i, "{", "}")
        end = len(body) if end < 0 else end
        return body[i + 1:end], end + 1
    if body[i] == '"':
        depth = 0
        for j in range(i + 1, len(body)):
            depth += {"{": 1, "}": -1}.get(body[j], 0)
            if body[j] == '"' and depth == 0 and body[j - 1] != "\\":
                return body[i + 1:j], j + 1
        return body[i + 1:], len(body)
    m = re.compile(r"[^,}\s]*").match(body, i)
    return m.group(0), m.end()


def parse_bib(text):
    entries = {}
    pos = 0
    while m := _ENTRY.search(text, pos):
        kind, opener = m.group(1).lower(), m.group(2)
        end = _balanced(text, m.end() - 1, opener, "}" if opener == "{" else ")")
        if end < 0:
            pos = m.end()
            continue
        body, pos = text[m.end():end], end + 1
        if kind in ("comment", "string", "preamble"):
            continue
        key, _, rest = body.partition(",")
        fields = {"type": kind}
        i = 0
        field = re.compile(r"[\s,]*([A-Za-z][\w:-]*)\s*=")
        while f := field.match(rest, i):
            value, i = _value(rest, f.end())
            name = f.group(1).lower()
            if name not in ("url", "doi", "eprint"):
                value = re.sub(r"[{}]", "", value)
            fields[name] = " ".join(value.split())
            # skip any "# concatenation" up to the next comma
            comma = rest.find(",", i)
            i = len(rest) if comma < 0 else comma + 1
        entries[key.strip()] = fields
    return entries
