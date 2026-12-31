"""Read a LaTeX paper: the files it pulls in, with its zero-argument macros written out.

Both checks read the paper through load(), so a number reads the same in each.
"""
import re
from pathlib import Path

MAX_DEPTH = 20              # macros inside macros
MAX_VALUE = 5_000           # characters one macro may stand for
MAX_ADDED = 2_000_000       # characters that expansion may add to one file
SYSTEM_FILES = {"glyphtounicode"}       # part of TeX itself, so never beside the paper

_INPUT = re.compile(r"\\(?:input|include|subfile)\{([^{}]+)\}")
_DEFINE = re.compile(r"\\(?:(?P<new>(?:re)?newcommand|providecommand)\*?\s*(?:\{\s*\\(?P<a>[A-Za-z@]+)\s*\}|\\(?P<b>[A-Za-z@]+))"
                     r"\s*(?P<args>(?:\[[^\]]*\]\s*)*)|def\s*\\(?P<c>[A-Za-z@]+)(?P<params>[^{}\n]*))(?=\{)")
_USE = re.compile(r"\\(?:([A-Za-z]+)(?:\{\})?|.)", re.S)


def blank(match):
    """Erase a region but keep its newlines, so line numbers stay right."""
    return "\n" * match.group(0).count("\n")


def body(text):
    """The document without comments, verbatim blocks and preamble."""
    start = (text := _visible(text)).find("\\begin{document}")
    if start >= 0:
        text = "\n" * text.count("\n", 0, start) + text[start + len("\\begin{document}"):]
    return text.split("\\end{document}")[0]


def _visible(text):
    return without_verbatim(re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1", text))


def without_verbatim(text):
    return re.sub(r"\\begin\{(verbatim|lstlisting|comment|minted|thebibliography)\*?\}.*?\\end\{\1\*?\}", blank, text, flags=re.S)


def _group_end(text, start):
    """Index just past the {...} that opens at start, or -1."""
    depth = 0
    for m in re.compile(r"\\.|[{}]", re.S).finditer(text, start):
        depth += {"{": 1, "}": -1}.get(m.group(0), 0)
        if depth == 0:
            return m.end()
    return -1


def _defined(text):
    """Yield (start, end, name, value) of each definition; value is None if it takes arguments."""
    pos = 0
    while m := _DEFINE.search(text, pos):
        end = _group_end(text, m.end())
        if end < 0:
            pos = m.end()
            continue
        plain = not (m["args"] or m["params"] or "").strip()
        yield m.start(), end, m["a"] or m["b"] or m["c"], text[m.end() + 1:end - 1] if plain else None
        pos = end


def definitions(texts, warnings):
    """{name: value} from all files. A macro defined in two ways is left alone: which one applies is not ours to guess."""
    found = {}
    for text in texts:
        for _, _, name, value in _defined(_visible(text)):
            if value is not None:
                value = re.sub(r"\\ensuremath\s*\{([^{}]*)\}", r"\1", re.sub(r"\\xspace\b\s*", "", value))
                value = " ".join(value.split())
            found.setdefault(name, set()).add(value)
    macros = {name: next(iter(values)) for name, values in found.items() if len(values) == 1}
    for name, values in found.items():
        if len(values) > 1 and any(re.search(r"\d", v or "") for v in values) and any(
                name in (u[1] for u in _USE.finditer(body(expand(t, {})))) for t in texts):
            warnings.append(f"\\{name} has more than one definition, so numbers written with it were not checked")

    done = {}

    def resolve(name, depth):
        """The macro's full text, or None if it is no plain macro, refers to itself, or is too long."""
        if name not in done:
            done[name] = None       # what a macro that refers to itself finds
            value, used, out, pos = macros.get(name), 0, [], 0
            if value is None or len(value) > MAX_VALUE or depth > MAX_DEPTH:
                return None
            for m in _USE.finditer(value):
                inner = resolve(m[1], depth + 1) if m[1] else None
                if inner is not None:
                    out += [value[pos:m.start()], inner]
                    used, pos = used + len(inner), m.end()
                    if used > MAX_VALUE:
                        return None
            done[name] = "".join(out) + value[pos:]
        return done[name]

    return {name: value for name in macros if (value := resolve(name, 0)) is not None}


def expand(text, macros):
    """Write the macros out and drop their definitions. Lines keep their numbers."""
    text = re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1%", text)       # a comment has nothing to expand
    out, pos = [], 0
    for start, end, _, _ in _defined(text):
        # a line that held only a definition stays a comment line, so it is no paragraph break
        rest = re.match(r"[ \t]*(?=%|\n|$)", text[end:])
        out += [text[pos:start], ("%\n" * text.count("\n", start, end)) + ("%" if rest else " ")]
        pos = end
    text = "".join(out) + text[pos:]
    added = 0

    def use(m):
        nonlocal added
        value = macros.get(m[1])
        if value is None or added + len(value) > MAX_ADDED:
            return m.group(0)
        added += len(value)
        return value

    return _USE.sub(use, text)


def captions(texts):
    """{file: caption} for each file a captioned table pulls in: the caption stays behind in the file around it."""
    named = {}
    for file, text in texts.items():
        for block in re.findall(r"\\begin\{table\*?\}.*?\\end\{table\*?\}", _visible(text), re.S):
            caption = re.search(r"\\caption\{((?:[^{}]|\{[^{}]*\})*)\}", block)
            if caption:
                for m in _INPUT.finditer(block):
                    named[Path(m.group(1).strip()).with_suffix("").name] = re.sub(r"\s+", " ", caption[1]).strip()
    return {file: named[file.stem] for file in texts if file.stem in named}


def load(path, warnings, flat=False):
    """{file: text} of the paper and each file its body pulls in, in reading order, with macros written out.

    Only files under the paper's folder are read. flat: the files were uploaded without folders, so also look for
    \\input by name alone.
    """
    root = Path(path).resolve().parent
    texts, preambles = {}, []

    def children(text):
        for m in _INPUT.finditer(text):
            name = m.group(1).strip()
            child = (root / name).resolve()
            if not child.suffix:
                child = child.with_suffix(".tex").resolve()
            if flat and child.is_relative_to(root) and not child.is_file():
                child = (root / child.name).resolve()
            if not child.is_relative_to(root):
                warnings.append(f"skipped \\input outside the paper folder: {m.group(1)}")
            elif child.is_file():
                yield child
            elif child.stem not in SYSTEM_FILES:
                warnings.append(f"\\input file not found: {m.group(1)}")

    def visit(file, into):
        if file in texts or file in into:
            return
        into[file] = text = file.read_text(encoding="utf-8-sig", errors="replace")
        if into is texts and "\\begin{document}" in _visible(text):
            preambles.append(_visible(text).split("\\begin{document}")[0])
        for child in children(body(text)):
            visit(child, into)

    visit(Path(path).resolve(), texts)
    extra = {}      # read for their macros only: what a preamble pulls in is not part of the text
    for preamble in preambles:
        for child in children(preamble):
            visit(child, extra)
    macros = definitions([*texts.values(), *extra.values()], warnings)
    return {file: expand(text, macros) for file, text in texts.items()}
