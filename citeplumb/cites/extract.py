"""Find citing sentences in LaTeX or Markdown."""
import re
from dataclasses import dataclass
from pathlib import Path

from .. import tex


@dataclass
class Citation:
    sentence: str   # cleaned sentence; citations shown as [key]
    keys: list
    file: str
    line: int


# Markers are \x00<index>\x00 (narrative cites use \x01 as the opening byte).
_MARK = re.compile(r"[\x00\x01](\d+)\x00")
_CITE = re.compile(
    r"\\(?!nocite)([A-Za-z]*[Cc]ite[A-Za-z]*)\*?"
    r"((?:\s*(?:\[[^\]]*\]\s*){0,2}\{[^{}]*\})+)"
)
_NOT_CITES = {"citestyle", "setcitestyle", "citereset", "defcitealias", "citeindextrue"}
_ABBREV = re.compile(
    r"(?:\b(?:e\.g|i\.e|et al|etc|vs|cf|Fig|Figs|Eq|Eqs|Sec|Secs|Ref|Refs|Tab|approx|resp|"
    r"Dr|Prof|No|Vol|pp|p|w\.r\.t)|\b[A-Z])\.$"
)


def _clean_tex(s):
    s = re.sub(r"\\(label|vspace|hspace|includegraphics)\*?(\[[^\]]*\])?\{[^{}]*\}", "", s)
    s = re.sub(r"\\(eq|auto|c|C)?ref\*?\{[^{}]*\}", "(ref)", s)
    s = re.sub(r"\\href\{[^{}]*\}", "", s)
    s = re.sub(r"\\([%&$#_{}])", lambda m: "\x02%d\x02" % ord(m.group(1)), s)
    s = s.replace("~", " ").replace("``", '"').replace("''", '"').replace("---", " - ").replace("--", "-")
    s = re.sub(r"\\[A-Za-z]+\*?(\[[^\]]*\])?", " ", s)
    s = re.sub(r"[{}]|\\\\|\\[,;: ]", " ", s)
    s = re.sub(r"\x02(\d+)\x02", lambda m: chr(int(m.group(1))), s)
    return s.replace("$", "")


def _sentences(block):
    """Yield (offset, sentence) pairs."""
    start = 0
    for m in re.finditer(r"""[.!?]["')\]}]*(?=\s+["'`(\[]*(?:[A-Z0-9\\$]|[\x00\x01])|\s*$)""", block):
        if m.group(0).startswith(".") and _ABBREV.search(block[start:m.start() + 1]):
            continue
        yield start, block[start:m.end()]
        start = m.end()
    if block[start:].strip():
        yield start, block[start:]


def _collect(block, groups, clean, file, first_line, out):
    # "A fact. \citep{x} Next..." -> the citation belongs to the sentence before it.
    block = re.sub(r"([.!?])([ \t\n]*)((?:\x00\d+\x00[ \t]*)+)(?=\s*(?:$|[A-Z]))",
                   r" \3\1\2", block)
    for offset, sentence in _sentences(block):
        ids = [int(i) for i in _MARK.findall(sentence)]
        if not ids:
            continue
        keys = list(dict.fromkeys(k for i in ids for k in groups[i]))
        text = _MARK.sub(lambda m: "[%s]" % ", ".join(groups[int(m.group(1))]), sentence)
        text = " ".join(clean(text).split()).replace(" .", ".").replace(" ,", ",")
        lead = len(sentence) - len(sentence.lstrip())
        line = first_line + block.count("\n", 0, offset + lead)
        out.append(Citation(text, keys, file, line))


def _blocks(text, boundary):
    """Split on boundary matches, yielding (first_line, block)."""
    pos = 0
    for m in boundary.finditer(text):
        yield text.count("\n", 0, pos) + 1, text[pos:m.start()]
        pos = m.end()
    yield text.count("\n", 0, pos) + 1, text[pos:]


def _extract_tex(text, name):
    text = tex.body(text).translate({0: None, 1: None})     # both mark citations below
    groups = []

    def mark(m):
        if m.group(1).lower() in _NOT_CITES:
            return m.group(0)
        args = re.sub(r"\[[^\]]*\]", "", m.group(2))
        keys = [k.strip() for g in re.findall(r"\{([^{}]*)\}", args) for k in g.split(",") if k.strip()]
        if not keys:
            return m.group(0)
        groups.append(keys)
        narrative = m.group(1).lower() in ("citet", "textcite", "citeauthor")
        return ("\x01" if narrative else "\x00") + f"{len(groups) - 1}\x00" + "\n" * m.group(0).count("\n")

    text = _CITE.sub(mark, text)
    boundary = re.compile(r"\n[ \t]*\n|\\(?:item\b|par\b|(?:sub)*section\*?\{[^{}]*\}|paragraph\*?\{[^{}]*\}|"
                          r"(?:begin|end)\{(?!math)[^{}]*\})")
    out = []
    for line, block in _blocks(text, boundary):
        _collect(block, groups, _clean_tex, name, line, out)
    return out


def extract_markdown(path):
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"^(```|~~~).*?^\1", tex.blank, text, flags=re.S | re.M)
    text = re.sub(r"<!--.*?-->|`[^`\n]*`", tex.blank, text, flags=re.S)
    groups = []
    key = r"(?<![\w.])@\{?([A-Za-z0-9_](?:[\w:.#$%&+?<>~/-]*[A-Za-z0-9_])?)\}?"

    def mark(m):
        keys = re.findall(key, m.group(1))
        if not keys:
            return m.group(0)
        groups.append(keys)
        return f"\x00{len(groups) - 1}\x00"

    text = re.sub(r"\[([^\[\]]*@[^\[\]]*)\](?!\()", mark, text)
    boundary = re.compile(r"\n[ \t]*\n|\n(?=[ \t]*(?:[-*+]|\d+\.|#{1,6})[ \t])|^#{1,6}.*$", re.M)
    out = []
    for line, block in _blocks(text, boundary):
        block = re.sub(r"^[ \t]*(?:[-*+]|\d+\.|>)[ \t]+", "", block, flags=re.M)
        _collect(block, groups, lambda s: re.sub(r"[*_]{1,3}(?=\S)|(?<=\S)[*_]{1,3}(?!\w)", "", s),
                 path.name, line, out)
    return out


TEX, MARKDOWN = (".tex", ".latex", ".ltx"), (".md", ".markdown")


def texts(path, warnings, flat=False):
    """{file: text} of the paper and every file it pulls in with \\input or \\include, in reading order."""
    if Path(path).suffix.lower() in TEX:
        return tex.load(path, warnings, flat)
    return {Path(path): Path(path).read_text(encoding="utf-8-sig", errors="replace")}


def files(path, flat=False):
    return list(texts(path, [], flat))


def extract(path, warnings, flat=False):
    suffix = Path(path).suffix.lower()
    if suffix in TEX:
        return [c for file, text in tex.load(path, warnings, flat).items() for c in _extract_tex(text, file.name)]
    if suffix in MARKDOWN:
        return extract_markdown(path)
    raise ValueError(f"unsupported input type: {suffix or '(none)'} (use .tex or .md)")
