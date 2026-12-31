"""Pull result-like numbers, with their context, out of a LaTeX or Markdown draft."""
import re
from dataclasses import dataclass

from ..tex import without_verbatim
from .numbers import find_numbers


@dataclass
class Claim:
    num: object
    line: int
    sentence: str          # readable context shown in reports
    scopes: list           # [(text, position of number)] from narrowest to widest
    kind: str = "prose"    # prose | table
    std: bool = False


HYPER = re.compile(
    r"(learning rate|batch size|weight decay|dropout|temperature|momentum|seed|epoch|step|layer|"
    r"head|dimension|window|\blr|\bk|\btop|alpha|beta|lambda|gamma)s?\s*(of|=|to|is|:|at)?\s*\$?\s*$", re.I)
REF = re.compile(
    r"(section|sec\.|§|table|tab\.|figure|fig\.|equation|eq\.|appendix|algorithm|chapter|step|"
    r"theorem|lemma|version|v)\s*~?\(?\s*$", re.I)
METRIC_CUE = re.compile(
    r"accuracy|\bacc\b|f1|precision|recall|auc|auroc|loss|bleu|rouge|latency|throughput|error|rmse|"
    r"\bmae\b|perplexity|score|points?\b|improv|outperform|reduc|speedup|faster|achiev|reach|obtain|yield", re.I)
# table headings that name a setting; anything that also reads as a metric is kept
SETTING = re.compile(
    r"(?:hyper-?param\w*\s+)?(?:#\s*(?:[LHA]|(?:of\s+)?(?:training\s+|train\s+|warm-?up\s+)?(?:epochs?|layers?|heads?|steps?|seeds?))|"
    r"(?:mini-?)?batch[\s-]?size|beam[\s-]?size|learning[\s-]?rate|(?:max\.?\s+)?seq(?:\.|uence)?\s+len(?:\.|gth)?|"
    r"warm-?up\s+(?:ratio|steps)|hidden\s+(?:size|dim(?:ension)?)|(?:training|train)\s+(?:steps|epochs))", re.I)
# names that are a setting as a column, or in a table of settings, but may be a method as a row
SETTING_COLUMN = re.compile(
    r"(?:hyper-?param.*|(?i:epochs?|layers?|heads?|seeds?|lr|weight decay|dropout|label smoothing|temperature|optimi[sz]er|"
    r"d_?(?:k|v|ff|model)|p_?drop|(?:bottleneck |rank )r|(?:lora )?(?:alpha|α)|epsilon(?:_\w+)?|length penalty)|[Nhk])")
SETTINGS_TABLE = re.compile(r"hyper-?\s?param|\bsettings\b|configurations?\b", re.I)
# a column only a description of the data has; two of them and the table holds no results
DATA_COLUMN = re.compile(
    r".*\b(?:length|classes|dimensions?|categor(?:y|ies)|instances|samples|features|(?:train|test)\w* size)\b.*", re.I)
# "# Train", "#objects": how much data there is, whichever way the table runs
DATA_COUNT = re.compile(
    r"\\?#\s*(?:num\w*\.?\s*)?(?:objects?|train\w*|val\w*|test|cat\w*|samples|instances|examples|features|classes)?\b\.?"
    r"(?:\s*(?:features|objects|samples))?", re.I)
# a caption that opens this way describes the data, even if it goes on to name a metric
DATA_CAPTION = re.compile(r"\W*(?:(?:data\s?sets?|data)\s+(?:properties|statistics|characteristics|details|summary)\b|"
                          r"(?:properties|statistics|characteristics|summary|details) of (?:the )?data\s?sets?\b)", re.I)
CLAUSE = re.compile(
    r";|:|\bcompared (?:to|with)\b|\bwhereas\b|\bwhile\b|\bversus\b|\bvs\.?(?=\s)|\bbut\b|\bagainst\b|"
    r"\bfollowed by\b|\bover\b|\bthan\b|,\s*and\b|\band\b(?=[^,;]*\d)|,(?=\s)", re.I)


def _is_setting(heading, column, caption=""):
    heading = heading.strip(" .:\\")
    if METRIC_CUE.search(heading):
        return False
    if SETTINGS_TABLE.search(caption):      # here "LoRA batch size" is one too, and r is a rank, not a correlation
        words = heading.split()
        ends = [" ".join(words[i:]) for i in range(len(words))]
        return any(SETTING.fullmatch(e) or SETTING_COLUMN.fullmatch(e) for e in ends) or heading in ("r", "d")
    return bool(SETTING.fullmatch(heading) or column and SETTING_COLUMN.fullmatch(heading))


def _clean_latex(src):
    src = without_verbatim(src)
    src = re.sub(r"\\begin\{(tikzpicture|pgfpicture)\}.*?\\end\{\1\}", lambda m: "\n" * m.group(0).count("\n"), src, flags=re.S)
    # \x02 keeps a comment-only line from looking like a paragraph break
    src = re.sub(r"(?m)^[ \t]*%.*$", "\x02", src)
    src = re.sub(r"(?<!\\)%.*", "", src)
    start = src.find(r"\begin{document}")
    if start >= 0:
        src = "\n" * src[:start].count("\n") + src[start:]
    end = src.find(r"\end{document}")
    if end >= 0:
        src = src[:end]
    end = src.find(r"\begin{thebibliography}")
    if end >= 0:
        src = src[:end]

    def blank(m):
        return "\n" * m.group(0).count("\n") + " "

    src = re.sub(r"\\(?:[A-Za-z]*[Cc]ite\w*|ref|eqref|autoref|cref|Cref|label|url|href|includegraphics|input|"
                 r"bibliography\w*|vspace|hspace|setlength|cmidrule|cline|rule|specialrule|addlinespace|color|rowcolor|cellcolor)\*?"
                 r"(?:\([^)]*\))?(?:\s*\[[^\]]*\])*(?:\s*\{[^{}]*\})+", blank, src)
    # lengths such as 0.5\textwidth or 2pt
    src = re.sub(r"\d*\.?\d+\s*(?:\\(?:textwidth|linewidth|columnwidth)|(?:pt|em|cm|mm|in)\b(?=[\]}]))", " ", src)
    src = src.replace(r"\%", "%").replace("{,}", ",").replace(r"\pm", "±").replace(r"$\times$", "x")
    src = src.replace(r"\_", "_").replace("~", " ").replace(r"\,", "").replace("$", " ")
    src = re.sub(r"\\(?:bf|it|sc|em|rm|tt|sf|tiny|scriptsize|footnotesize|small|normalsize|large|bfseries|itshape|scshape)\b[ \t]*",
                 "", src)
    src = re.sub(r"\\textcolor\s*\{[^{}]*\}", r"\\text", src)
    for _ in range(5):      # \textbf{\underline{x}}
        src = re.sub(r"\\(?:textbf|textit|emph|mathbf|texttt|underline|textsc|mathrm|textsubscript|text)\s*\{([^{}]*)\}", r" \1 ", src)
    # an exponent is part of a formula, and a dagger is a footnote
    return re.sub(r"\^\s*(?:\{\s*)?(?:[-+]?[\d.]+|\\d?dagger\b|\*+)(?:\s*\})?", " ", src)


def _in_setting_list(num, before, text):
    """learning rate (among 5e-5, 4e-5, and 3e-5): the later numbers of a list that starts at a setting."""
    m = re.search(r"((?:\s|[,(\[{]|\b(?:and|or|among|from|in|of|between)\b|(?<!\d)[-+]?\d[\d.,]*(?![\d.,])(?:e[-+]?\d+)?)*)$", before, re.I)     # a number is one whole run
    earlier = find_numbers(m[1])
    if not HYPER.search(before[:m.start()]):
        return False
    if num.percent or METRIC_CUE.search(text[num.end:num.end + 25]):
        return False
    if not earlier:         # "dropout, 0.84" is no list; "learning rate (among 5e-5" is
        return bool(re.search(r"[(\[{]|\b(?:among|from|in|between)\b", m[1], re.I))
    return bool(earlier[-1].value and 0.01 <= abs(num.value / earlier[-1].value) <= 100)


def _skip(num, text, strict):
    before = text[:num.start]
    plain_int = num.decimals <= 0 and not num.percent and "," not in num.raw
    if REF.search(before) or re.search(r"\[[\d,\s\-]*$", before):
        return True
    if plain_int and 1900 <= num.value <= 2099:
        return True
    if HYPER.search(before) or _in_setting_list(num, before, text):
        return True
    if re.search(r"(?:(?<!\w)_\{?\w+\}?|\bP_\{?drop\}?)\s*=\s*$", before):      # \beta_1=0.9, its command already gone
        return True
    if re.search(r"[A-Za-z]-$", before):  # GPT-4, ResNet-50, CIFAR-10
        return True
    if strict and plain_int:
        # bare integers in prose count only when they sit right next to a metric word
        near = before[-30:] + " " + text[num.end:num.end + 15]
        if num.value < 20 or not METRIC_CUE.search(near):
            return True
    return False


def _clauses(sentence, pos):
    bounds = [0] + [m.end() for m in CLAUSE.finditer(sentence)] + [len(sentence)]
    for a, b in zip(bounds, bounds[1:]):
        if a <= pos < b:
            return sentence[a:b], pos - a
    return sentence, pos


def _prose_claims(block, line0, skipped):
    claims = []
    previous = ""
    for m in re.finditer(r"(?:[^.!?]|[.!?](?!\s+[A-Z\\]|\s*$)|(?<=vs)\.|(?<=Fig)\.|(?<=Eq)\.)+[.!?]?", block, re.S):
        raw = m.group(0)
        sent = re.sub(r"[\s\x02]+", " ", raw).strip()
        if not sent:
            continue
        lead = len(raw) - len(raw.lstrip())
        offset = 0
        for num in find_numbers(sent):
            if _skip(num, sent, strict=True):
                skipped.append(num.raw)
                continue
            at = raw.find(num.raw.rstrip("% "), offset)
            offset = at + 1 if at >= 0 else offset
            line = line0 + block[:m.start() + max(at, lead)].count("\n")
            # in "A and B reach x and y, respectively" no clause tells which name goes with which number
            listed = re.search(r"\brespectively\b|\d%?,?\s+and\s+\d", sent)
            clause = (sent, num.start) if listed else _clauses(sent, num.start)
            std = bool(re.search(r"(±|\+/-|\+-)\s*$", sent[:num.start]))
            claims.append(Claim(num, line, sent, [clause, (sent, num.start), (previous, len(previous))],
                                "prose", std))
        previous = sent
    return claims


def _table_claims(rows, caption, skipped):
    """rows: [(line, [cell, ...])]"""
    def numeric(cell):
        return bool(re.fullmatch(r"[\s$(){}↑↓*]*[-+]?[\d,]*\.?\d+\s*%?(\s*(±|\+/-)\s*[\d.]+\s*%?)?[\s$(){}↑↓*]*", cell))

    first = next((i for i, (_, r) in enumerate(rows) if any(numeric(c) for c in r[1:])), None)
    if first is None:
        return []
    width = max(len(r) for _, r in rows)
    headers = [" ".join(r[c] for _, r in rows[:first] if c < len(r)).strip() for c in range(width)]
    data = [h for h in headers[1:] if DATA_COLUMN.fullmatch(h) and not METRIC_CUE.search(h)]
    described = len(data) >= 2 and 2 * len(data) > len(headers) - 1      # mostly about the data: no results in it
    hyper = bool(re.search(r"hyper-?\s?param", caption, re.I)) and not METRIC_CUE.search(caption)
    claims, carried = [], {}
    for line, row in rows[first:]:
        labels = []
        for c, cell in enumerate(row):
            if numeric(cell) and c > 0:
                break
            if not cell and c in carried:
                cell = carried[c]
            carried[c] = cell
            if cell not in labels[-1:]:         # a cell that spans columns is one label
                labels.append(cell)
        setting_row = _is_setting(labels[-1] if labels else "", False, caption)
        counted = bool(labels and DATA_COUNT.fullmatch(labels[-1].strip()))
        label = " ".join(labels)
        for c, cell in enumerate(row):
            if c == 0 or not numeric(cell):
                continue
            head = headers[c]
            setting = (bool(DATA_CAPTION.match(caption)) or counted or DATA_COUNT.fullmatch(head.strip()) and not re.search("tree|layer|param", head, re.I)
                       or described or len(data) >= 2 and head in data or hyper and not METRIC_CUE.search(f"{head} {label}")
                       or _is_setting(head, True, caption) or setting_row and not METRIC_CUE.search(head))
            for num in find_numbers(cell):
                if setting:
                    skipped.append(num.raw)
                    continue
                num.percent = num.percent or "%" in head
                std = bool(re.search(r"(±|\+/-)\s*$", cell[:num.start]))
                cell_ctx = f"{label} | {head}"
                shown = f"table row '{label}', column '{head}'" + (f" — {caption}" if caption else "")
                claims.append(Claim(num, line, shown, [(cell_ctx, len(cell_ctx)), (caption, 0)], "table", std))
    return claims


def _cells(row):
    out = []
    for cell in re.split(r"(?<!\\)&", row):
        cell = cell.strip()
        span = 1
        m = re.search(r"\\multicolumn\{(\d+)\}\{[^{}]*\}\{(.*)\}", cell, re.S)
        if m:
            span, cell = min(int(m[1]), 50), m[2]
        cell = re.sub(r"\\multirow\{[^{}]*\}\{[^{}]*\}\{(.*)\}", r"\1", cell)
        cell = re.sub(r"\\(toprule|midrule|bottomrule|hline|uparrow|downarrow)", " ", cell)
        cell = re.sub(r"\^\s*", " ", re.sub(r"\\(?:[;:! ]|q?quad\b)|[{}]", " ", cell))
        cell = re.sub(r"_\s+", "_", re.sub(r"\\([&#])", r"\1", cell))
        out.extend([re.sub(r"\s+", " ", cell).strip()] * span)
    return out


def _latex(src, around=""):
    src = _clean_latex(src)
    claims, skipped = [], []

    def table(m):
        block = m.group(0)
        line0 = src[:m.start()].count("\n") + 1
        cap = re.search(r"\\caption\{((?:[^{}]|\{[^{}]*\})*)\}", block)
        caption = re.sub(r"\s+", " ", cap[1]).strip() if cap else around
        for t in re.finditer(r"\\begin\{(tabular\*?|tabularx)\}(?:\{[^{}]*\})?\{(?:[^{}]|\{[^{}]*\})*\}(.*?)\\end\{\1\}",
                             block, re.S):
            rows, pos = [], t.start(2)
            for raw in re.split(r"(\\\\(?:\[[^\]]*\])?)", t[2]):
                if raw.startswith("\\\\"):
                    pos += len(raw)
                    continue
                raw = raw.replace("\x02", " ")
                body = re.sub(r"\\(toprule|midrule|bottomrule|hline)", " ", raw)
                if body.strip():
                    # the row starts at its first cell, not at a \midrule above it
                    lead = body[:len(body) - len(body.lstrip())].count("\n")
                    rows.append((line0 + block[:pos].count("\n") + lead, _cells(body)))
                pos += len(raw)
            claims.extend(_table_claims(rows, caption, skipped))
        return "\n" * block.count("\n")

    src = re.sub(r"\\begin\{table\*?\}.*?\\end\{table\*?\}", table, src, flags=re.S)
    src = re.sub(r"\\begin\{(tabular\*?|tabularx)\}.*?\\end\{\1\}", table, src, flags=re.S)
    src = re.sub(r"\\(?:sub)*(?:section|paragraph)\*?\{([^{}]*)\}", "\x0c\\1.\x0c", src)
    src = re.sub(r"\\(?:begin|end)\{[^{}]*\}(\[[^\]]*\])?|\\item\b", "\x0c", src)
    src = re.sub(r"\\[A-Za-z]+\*?", " ", src)
    return claims + _paragraphs(src, skipped), skipped


def _paragraphs(src, skipped):
    claims = []
    for m in re.finditer(r"(?:[^\n\x0c]|\n(?![ \t]*\n))+", src):
        claims.extend(_prose_claims(m.group(0).replace("\x02", ""), src[:m.start()].count("\n") + 1, skipped))
    return claims


def _markdown(src):
    def blank(m):
        return "\n" * m.group(0).count("\n")

    src = re.sub(r"^```.*?^```", blank, src, flags=re.S | re.M)
    src = re.sub(r"<!--.*?-->", blank, src, flags=re.S)
    src = re.split(r"^#+\s*(?:references|bibliography)\s*$", src, flags=re.I | re.M)[0]
    src = re.sub(r"\]\([^)]*\)", "]", src)
    src = re.sub(r"https?://\S+", " ", src)
    src = re.sub(r"\*\*|__|`|\$", "", src)
    claims, skipped = [], []
    lines = src.split("\n")
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            rows, start = [], i
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                if not re.fullmatch(r"[\s|:\-]+", lines[i]):
                    rows.append((i + 1, [c.strip() for c in lines[i].strip().strip("|").split("|")]))
                lines[i] = ""
                i += 1
            caption = next((l.strip() for l in reversed(lines[max(0, start - 3):start]) if l.strip()), "")
            claims.extend(_table_claims(rows, caption, skipped))
        else:
            lines[i] = re.sub(r"^\s*(#+|\d+[.)]|[-*+>])\s+(\d+(\.\d+)*\s+)?", "", lines[i]) if re.match(
                r"\s*(#|\d+[.)]\s|[-*+>]\s)", lines[i]) else lines[i]
            i += 1
    return claims + _paragraphs("\n".join(lines), skipped), skipped


def extract(text, is_latex, around=""):
    """Return (claims, skipped_numbers). around: the caption of the table this file was included in."""
    claims, skipped = _latex(text, around) if is_latex else _markdown(text)
    claims.sort(key=lambda c: c.line)
    return claims, skipped
