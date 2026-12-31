"""Terminal and HTML output, both made from the report dict alone."""
import base64
import html
import re
import textwrap
from functools import lru_cache
from pathlib import Path

from .check import CITATION_ORDER, LEVEL, NUMBER_ORDER
from .cites.judge import NOT_SUPPORTED, PARTLY, SUPPORTED, UNCHECKED
from .nums.match import AMBIGUOUS, NOT_FOUND, TRACED, WRONG

LABEL = {NOT_SUPPORTED: "Not supported", PARTLY: "Partly supported", UNCHECKED: "Couldn't check", SUPPORTED: "Supported",
         WRONG: "Wrong context", NOT_FOUND: "Not found", AMBIGUOUS: "Ambiguous", TRACED: "Traced"}
ORDER = ["bad", "warn", "unsure", "good"]
GROUP = {"bad": "Look at these first", "warn": "Look at these first", "unsure": "Check these yourself",
         "good": "These hold up"}


def plain(text):
    """No control characters, so text from a file cannot drive the terminal."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def items(report):
    """Every claim of both kinds in the order of the paper, as (kind, claim, level)."""
    out = [(kind, c, LEVEL.get(c["verdict"], "unsure")) for kind in ("citations", "numbers")
           for c in (report[kind] or {}).get("claims", [])]
    files = list(dict.fromkeys(c["file"] for _, c, _ in out))
    files.sort(key=lambda f: f != report["input"])
    return sorted(out, key=lambda i: (files.index(i[1]["file"]), i[1]["line"]))


def headline(report):
    t = report["totals"]
    total, look = sum(t.values()), t["bad"] + t["warn"]
    if not total:
        return "Nothing was checked"
    noun = "claim" if total == 1 else "claims"
    if look:
        return f"{look} of {total} {noun} {'needs' if look == 1 else 'need'} another look"
    if t["unsure"]:
        return f"{t['unsure']} of {total} {noun} couldn't be settled"
    return "The claim holds up" if total == 1 else f"All {total} claims hold up"


def summary_lines(report):
    """What each check covered, including what it did not."""
    lines = []
    for kind, order, noun in (("citations", CITATION_ORDER, "Citations"), ("numbers", NUMBER_ORDER, "Numbers")):
        part = report[kind]
        if part is None:
            lines.append(f"{noun}: not checked. {report['not_run'].get(kind, '')}".strip())
            continue
        text = f"{noun}: " + (", ".join(f"{part['counts'].get(v, 0)} {LABEL[v].lower()}" for v in order))
        if kind == "numbers" and part["not_checked"]:
            text += f". {part['not_checked']} more were skipped as not results (years, references, settings)"
        lines.append(text + ".")
        if part.get("aliases"):
            lines.append("Names taken from your alias file: " + "; ".join(
                f"{name} = {' / '.join(phrases)}" for name, phrases in part["aliases"].items()) + ".")
    return lines


def notes(report):
    return [n for n in [(report["numbers"] or {}).get("note")] if n]


def warnings(report):
    return list(dict.fromkeys(w for kind in ("citations", "numbers") for w in (report[kind] or {}).get("warnings", [])))


def _where(rec):
    return f"{rec['file']}, {rec['row']}, {rec['column']}"


def terminal(report, show_all=False):
    lines = []
    if report["example"]:
        lines.append("EXAMPLE: the citation verdicts below are scripted, no model was called.")
    wrap = lambda text, lead="  ": textwrap.fill(plain(text), 96, initial_indent="  ", subsequent_indent=lead)
    for kind, c, level in sorted(items(report), key=lambda i: ORDER.index(i[2])):
        if level == "good" and not show_all:
            continue
        what = c["key"] if kind == "citations" else c["text"]
        lines.append(f"\n[{LABEL[c['verdict']].upper()}] {plain(what)}  ({plain(c['file'])}:{c['line']})")
        lines.append(wrap(c["sentence"] if kind == "citations" else c["context"][:300]))
        if level != "good":
            lines.append(wrap("why: " + c["reason"], "       "))
        if kind == "numbers":
            lines += [wrap(f"value is at: {_where(s)} = {s['value']:g}") for s in c["sources"][:3]]
            lines += [wrap(f"sentence points to: {_where(s)} = {s['value']:g}") for s in c["expected"][:2]]
    lines += [f"warning: {plain(w)}" for w in warnings(report)]
    lines += [f"note: {plain(n)}" for n in notes(report)]
    lines += ["", headline(report) + "."] + [plain(line) for line in summary_lines(report)]
    if report["citations"]:
        lines.append(f"{report['citations']['calls']} model call(s).")
    return "\n".join(lines)


UI = Path(__file__).parent / "ui"
FONTS = (("Schibsted Grotesk", "schibsted-grotesk.woff2"), ("Martian Mono", "martian-mono.woff2"))
# the same drawings as in ui/press.js and ui/index.html
_FRAME = "M1 1h14v14H1zM2.5 2.5v11h11v-11z"
_MARK = {"bad": "M1 1h14v14H1zM4.6 5.7 6.9 8 4.6 10.3 5.7 11.4 8 9.1 10.3 11.4 11.4 10.3 9.1 8 11.4 5.7 10.3 4.6 "
                "8 6.9 5.7 4.6z",
         "warn": _FRAME + "M4 4v8h8z",
         "unsure": _FRAME + "M4 7.2h1.6v1.6H4zM7.2 7.2h1.6v1.6H7.2zM10.4 7.2H12v1.6h-1.6z",
         "good": _FRAME + "M4.3 8.1 5.4 7 7.2 8.8 10.6 5.1 11.7 6.2 7.2 11z"}
BRAND = "M2 2h6v3H5v14h3v3H2zM22 2h-6v3h3v14h-3v3h6zM11 2h2v10h2v2l-3 5-3-5v-2h2z"


@lru_cache(maxsize=1)
def _style():
    """The app's stylesheets with the fonts inside, so the report is one file that needs no network."""
    faces = "".join(
        f"@font-face{{font-family:\"{family}\";font-weight:100 900;src:url(data:font/woff2;base64,"
        f"{base64.b64encode((UI / 'fonts' / name).read_bytes()).decode()}) format(\"woff2\")}}\n" for family, name in FONTS)
    return faces + "".join((UI / name).read_text(encoding="utf-8") for name in ("press.css", "ledger.css"))


def e(value):
    return html.escape(str(value), quote=True)


def _sentence_case(text):
    return e(str(text)[:1].upper() + str(text)[1:])


def _badge(verdict, hidden=False):
    level = LEVEL.get(verdict, "unsure")
    word = f'<span class="vh">{e(LABEL.get(verdict, verdict))}</span>' if hidden else e(LABEL.get(verdict, verdict))
    return (f'<span class="verdict v-{level}"><svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" '
            f'fill-rule="evenodd" d="{_MARK[level]}"/></svg>{word}</span>')


def _citation(c, level, ident):
    before, key, after = str(c["sentence"]).partition(str(c["key"]))
    cited = e(c["title"]) if c["title"] else f"<code>{e(c['key'])}</code>"
    out = (f'<article id="{ident}" class="cite {"fine" if level == "good" else "look"}"><div>{_badge(c["verdict"])}'
           f'<code class="where">{e(c["file"])}, line {e(c["line"])}</code></div><div><p class="claim">{e(before)}'
           f'<code>{e(key)}</code>{e(after)}</p><p class="cited">Cites {cited}</p></div>'
           f'<div><p class="why">{_sentence_case(c["reason"])}</p>')
    if c["quote"]:
        found = c["quote_verified"]
        note = "Quote found in the source." if found else "Quote NOT found in the source; do not rely on it."
        out += f'<blockquote{"" if found else " class=unfound"}>{e(c["quote"])}</blockquote><p class="mute">{note}</p>'
    if c["source"]:
        out += (f'<p class="mute">Source: <code>{e(c["source"])}</code>{" (abstract only)" if c["abstract_only"] else ""}</p>')
    return out + "</div></article>"


def _labels(rec):
    labels = [f"{k}={v}" for k, v in rec["labels"].items() if k != "metric" and not re.fullmatch(r"(run|key)\d+", k)]
    return e(", ".join(labels + ([rec["derived"]] if rec["derived"] else [])))


def _cell(rec, lead, cls="src"):
    more = f'<div class="lead">{_labels(rec)}</div>' if _labels(rec) else ""
    return (f'<div class="{cls}"><b>{rec["value"]:g}</b><div><div class="lead">{lead}</div><code>{e(_where(rec))}</code>'
            f'{more}</div></div>')


def _number(c, level, ident):
    marked, text = f'<mark class="v-{level}">{e(c["text"])}</mark>', c["context"]
    if c["start"] is not None and text[c["start"]:].startswith(c["text"]):
        claim = f'{e(text[:c["start"]])}{marked}{e(text[c["start"] + len(c["text"]):])}'
    elif c["cell"]:
        claim = f'{e(c["cell"].replace(" | ", ", "))}: {marked}' + (f' <span class="mute">{e(c["caption"])}</span>' if c["caption"] else "")
    else:
        claim = f"{e(text)} {marked}"
    why = f'{_sentence_case(c["reason"])}.'
    head = f'<div class="finding-head">{_badge(c["verdict"], level == "good")}<b>{e(c["text"])}</b></div>'
    if level == "good":
        body = "".join(f'<p class="from"><b>{s["value"]:g}</b><code>{e(_where(s))}</code>'
                       f'<span class="mute">{_labels(s)}</span></p>' for s in c["sources"])
        body += f'<p class="note mute">{why}</p>' if c["derived"] else ""
    else:
        lead = "Could be" if c["verdict"] == AMBIGUOUS else "This value is at"
        body = f"<p>{why}</p>" + "".join(_cell(s, lead) for s in c["sources"])
        body += "".join(_cell(s, "The sentence points to", "src expected") for s in c["expected"])
    return (f'<article id="{ident}" class="num {"fine" if level == "good" else "look"}"><code class="where">{e(c["file"])}, '
            f'line {e(c["line"])}</code><p class="claim">{claim}</p><div class="finding">{head}{body}</div></article>')


def render_html(report):
    rows = [(f"r{i}", *item) for i, item in enumerate(items(report))]
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; font-src data:">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>citeplumb: {e(report['input'])}</title><style>{_style()}</style></head><body><div class=\"sheet\">",
           f'<header class="top flood"><span class="brand"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" '
           f'd="{BRAND}"/></svg>citeplumb</span><code>{e(report["input"])}</code></header><main class="reveal">',
           f'<section class="results-head flood runs"><h1 class="headline">{e(headline(report))}</h1>']
    out += [f'<p class="mute">{e(line)}</p>' for line in summary_lines(report)]
    if report["example"]:
        out.append('<p class="mute"><strong>Example.</strong> The citation verdicts are scripted sample data about invented '
                   "papers. No model was called.</p>")
    if report["citations"]:
        c = report["citations"]
        out.append('<p class="mute">Citation verdicts are a model\'s opinion, for triage. A quote that was found only shows the '
                   f'words are in the source. Model: {e(c["model"])}, {e(c["calls"])} call(s).</p>')
    if report["numbers"]:
        out.append('<p class="mute">Traced means consistent with that cell, not proven correct.</p>')
    out += [f'<p class="mute">Warning: {e(w)}</p>' for w in warnings(report)]
    out += [f'<p class="mute">{e(n)}</p>' for n in notes(report)]
    out.append(f'</section><section class="band map"><ol class="strip{" dense" if len(rows) > 48 else ""}" aria-hidden="true">')
    for i, (ident, kind, c, level) in enumerate(rows):
        label = f'[{c["key"]}]' if kind == "citations" else c["text"]
        out.append(f'<li class="v-{level}" style="--i:{i}"><a href="#{ident}" tabindex="-1" title="line {e(c["line"])}: '
                   f'{e(LABEL.get(c["verdict"], c["verdict"]))}">{e(label)}</a></li>')
    out.append('</ol></section><div class="ledger">')
    group = None
    for ident, kind, c, level in sorted(rows, key=lambda r: ORDER.index(r[3])):
        if GROUP[level] != group:
            group = GROUP[level]
            out.append(f'<h2 class="group">{group}</h2>')
        out.append((_citation if kind == "citations" else _number)(c, level, ident))
    out.append("</div></main></div></body></html>")
    return "".join(out)
