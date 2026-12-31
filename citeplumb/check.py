"""Run one or both checks on a paper and put the outcome in one report (a plain dict, saved as report.json)."""
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

from . import __version__, aliases, tex
from .cites import extract as cite_extract
from .cites.bib import parse_bib
from .cites.judge import NOT_SUPPORTED, PARTLY, SUPPORTED, UNCHECKED, Verdict
from .cites.sources import Source, resolve
from .nums import terms
from .nums.extract import extract as extract_numbers
from .nums.index import build_index
from .nums.match import (AMBIGUOUS, NOT_FOUND, RUN_FIELD, TRACED, WRONG, Vocabulary, match_all,
                         unnamed_versions)

# how much attention each verdict needs, worst first; only the last is a pass
LEVEL = {NOT_SUPPORTED: "bad", WRONG: "bad", PARTLY: "warn", NOT_FOUND: "warn",
         UNCHECKED: "unsure", AMBIGUOUS: "unsure", SUPPORTED: "good", TRACED: "good"}
CITATION_ORDER = [NOT_SUPPORTED, PARTLY, UNCHECKED, SUPPORTED]
NUMBER_ORDER = [WRONG, NOT_FOUND, AMBIGUOUS, TRACED]
# reports of this and related tools must not be read back as results and "confirm" the paper
SKIP_DIRS = {"citeplumb-report", "citecheck-report", "numtrace-report", "node_modules", "__pycache__"}
NO_RESULTS = "No results files were given, so no numbers were checked."
NO_SOURCES = "No .bib file and no sources were given, so no citations were checked."
NOT_ASKED = "Not asked for."


def read_bib(paths):
    bib = {}
    for path in paths:
        bib.update(parse_bib(Path(path).read_text(encoding="utf-8", errors="replace")))
    return bib


# ---- citations

def citation_section(rows, model, calls=0, cost=0.0, warnings=()):
    counts = {v: sum(r["verdict"] == v for r in rows) for v in CITATION_ORDER}
    return {"model": model, "calls": calls, "cost_usd": round(cost, 4), "counts": counts,
            "warnings": list(dict.fromkeys(warnings)), "claims": rows}


def citation_row(cite, key, title, source, verdict, origin=None):
    return {"file": cite.file, "line": cite.line, "sentence": cite.sentence, "key": key, "title": title,
            "source": source.origin if origin is None else origin, "abstract_only": source.abstract_only,
            **vars(verdict)}


def check_citations(paper, bib_paths, sources_dir, fetcher, judge, max_calls=20, dry_run=False,
                    progress=lambda *a: None, stop=lambda: False, flat=False):
    """Returns (section, {key: Source})."""
    warnings = []
    citations = cite_extract.extract(paper, warnings, flat)
    bib = read_bib(bib_paths)
    if not citations:
        warnings.append("no citations were found, so none were checked")
    found, verdicts, rows = {}, {}, []
    pairs = [(c, k) for c in citations for k in c.keys]
    for n, (cite, key) in enumerate(pairs, 1):
        entry = bib.get(key)
        progress(n, len(pairs), key, False)
        if stop():
            found.setdefault(key, Source(error="stopped before this check"))
        if key not in found:
            found[key] = resolve(key, entry, sources_dir, fetcher)
        source, memo = found[key], (cite.sentence, key)
        if memo not in verdicts:
            if stop():
                verdicts[memo] = Verdict(UNCHECKED, "stopped before this check")
            elif source.error:
                verdicts[memo] = Verdict(UNCHECKED, source.error)
            elif dry_run:
                verdicts[memo] = Verdict(UNCHECKED, "dry run: source found but not judged")
            elif judge.calls >= max_calls:
                verdicts[memo] = Verdict(UNCHECKED, f"the call cap of {max_calls} was reached")
            else:
                progress(n, len(pairs), key, True)
                verdicts[memo] = judge.judge(cite.sentence, key, (entry or {}).get("title", ""), source)
        rows.append(citation_row(cite, key, (entry or {}).get("title", ""), source, verdicts[memo]))
        if entry is None and bib_paths:
            warnings.append(f"'{key}' is not in the .bib")
    return citation_section(rows, judge.model, judge.calls, judge.cost_usd, warnings), found


# ---- numbers

def result_filter(root, exclude=(), contains=lambda path: True):
    """For build_index: leave out hidden folders, our own reports, and the sources (their numbers are not yours)."""
    root, exclude = Path(root), [Path(p).resolve() for p in exclude if p]

    def allow(path):
        parts = path.relative_to(root).parts[:-1]
        if any(p in SKIP_DIRS or p.startswith(".") for p in parts):
            return ""
        full = path.resolve()
        if any(full == e or e in full.parents for e in exclude):
            return ""
        return None if contains(path) else "it points outside the project folder"
    return None if root.is_file() else allow


def pick_runs(root, names, allow=None):
    """allow() for build_index: wherever a chosen folder sits beside other folders, only the chosen ones are read.
    Anywhere none of them is, everything is read as before. Folders only: files side by side are too often different
    collections of results rather than versions of one, and leaving them out would accuse correct numbers."""
    root = Path(root)
    wanted = {terms.norm(n): n for n in names}
    beside, seen = set(), set()      # the places holding a chosen folder
    for path in root.rglob("*"):
        if path.is_dir() and terms.norm(path.name) in wanted:
            seen.add(terms.norm(path.name))
            beside.add(path.relative_to(root).parent)
    if missing := [n for key, n in wanted.items() if key not in seen]:
        raise ValueError(f"no results folder is called {', '.join(missing)}")

    def chosen(path):
        parts = path.relative_to(root).parts
        if any(Path(*parts[:i]) in beside and terms.norm(part) not in wanted for i, part in enumerate(parts[:-1])):
            return ""
        return allow(path) if allow else None
    return chosen


def version_names(versions, root):
    """The competing versions that are folders of the results, so they can be picked; the common ones first."""
    root = Path(root)
    used = Counter()
    for path in root.rglob("*"):
        if path.is_file():
            used.update({terms.norm(p) for p in path.relative_to(root).parts[:-1]})
    names = {name for f, found in versions.items() if RUN_FIELD.fullmatch(f) for name in found
             if used[terms.norm(name)]}
    return sorted(names, key=lambda n: (-used[terms.norm(n)], n))


def _spare_other_versions(found, claims, everything, names):
    """A paper's tables need not all report the same version. A number the chosen folders do not hold is only held
    against the paper if most of its table row does come from them; otherwise it is left open."""
    accused = (WRONG, NOT_FOUND)
    if not any(r.verdict in accused for r in found):
        return found
    rows = {}
    for r in found:
        if r.claim.kind == "table":
            rows.setdefault(r.claim.line, []).append(r.verdict == TRACED)
    full = match_all(claims, everything, names)
    for i, (now, before) in enumerate(zip(found, full)):
        row = rows.get(now.claim.line, []) if now.claim.kind == "table" else []
        if now.verdict in accused and before.verdict not in accused and not 2 * sum(row) > len(row):
            found[i] = replace(now, verdict=AMBIGUOUS, sources=before.sources,
                               reason="not in the folders you ticked; it may come from one you left out")
    return found


def _has_number(text, num):
    """Is this number, as written, in the text? Short whole numbers are everywhere, so they never count."""
    digits = re.sub(r"[%\s]", "", num.raw)
    if len(re.sub(r"\D", "", digits)) < 2 or not text:
        return False
    unit = r"\s*(?:%|per\s?cent\b)" if num.percent else ""
    return re.search(r"(?<![\w.,-])" + re.escape(digits) + r"(?![.,]?\d)" + unit, " ".join(text.split())) is not None


def _look_in_sources(result, file, citations, sources):
    """A number in a citing sentence may be the cited paper's. Say so, and never let it pass silently."""
    claim = result.claim
    near = [c for c in citations if c.file == file and c.line <= claim.line <= c.line + 12
            and claim.num.raw.rstrip("% ") in c.sentence]
    if result.verdict not in (WRONG, NOT_FOUND) or claim.kind != "prose" or not near:
        return
    keys = max(near, key=lambda c: c.line).keys
    holders = [k for k in keys if _has_number(sources[k].text if k in sources else "", claim.num)]
    if holders and result.verdict == NOT_FOUND:
        result.verdict = AMBIGUOUS
        result.reason = (f"not in your results, but the source cited here ({', '.join(holders)}) contains this number. "
                         "Check that it means the same thing there")
    elif holders:
        result.reason += f". The source cited here ({', '.join(holders)}) contains it too"
    else:
        unread = [k for k in keys if not (k in sources and sources[k].text)]
        result.reason += (f". If it comes from the cited work ({', '.join(keys)}), "
                          + ("that text was not available to look in" if unread else "it was not found in that text"))


def check_numbers(paper, results, sources=None, allow=None, flat=False, alias_file=None, runs=()):
    """Trace every result number in the paper, and in the files it includes, to a cell of the results.

    alias_file: names the paper uses for the results (see aliases.py); by default the one beside the paper, if any.
    """
    warnings, items, skipped = [], [], []
    citations = cite_extract.extract(paper, warnings, flat)
    records, notes = build_index(results, allow or result_filter(results))
    everything = records
    if runs:
        chosen = pick_runs(results, runs)
        records = [r for r in everything if chosen(Path(results) / r.file) is None]
    warnings += notes
    if not records:
        warnings.append("no numbers were found in the results")
    beside = Path(paper).resolve().parent / aliases.FILE
    names = aliases.load(alias_file or beside) if alias_file or beside.exists() else {}
    warnings += aliases.verify(names, records)
    vocab, read = Vocabulary(records, names), []
    texts = cite_extract.texts(paper, [], flat)
    around = tex.captions(texts)
    for path, text in texts.items():
        claims, left = extract_numbers(text, path.suffix.lower() in cite_extract.TEX, around.get(path, ""))
        skipped += left
        read += claims
        found = match_all(claims, records, names, vocab)
        if runs:
            found = _spare_other_versions(found, claims, everything, names)
        for result in found:
            _look_in_sources(result, path.name, citations, sources or {})
            items.append((path.name, result))
    if not items:
        warnings.append("no result numbers were found in the paper, so none were checked")
    # only worth saying when something did not trace
    versions = unnamed_versions(read, records, vocab) if any(r.verdict != TRACED for _, r in items) else {}
    pickable = version_names(versions, results) if versions and not Path(results).is_file() else []
    if versions:
        found = sorted(set().union(*versions.values()))
        shown = ", ".join((pickable or found)[:4]) + (", ..." if len(found) > 4 else "")
        warnings.append(f"the results hold more than one version of the same result ({shown}) and the paper does not "
                        "say which it reports, so numbers may come back ambiguous. Choose the folders the paper reports "
                        f"(--runs on the command line), or name that version in {aliases.FILE} with the word the paper "
                        "uses for it")
    section = number_section(items, skipped, warnings, names)
    # what the person chose is said wherever the result is shown, but it is not a fault, so not a warning
    note = (f"You chose {', '.join(runs)}: where one of these sits beside other folders, the others were not "
            "read.") if runs else ""
    if vocab.expanded:
        read_as = ", ".join(f"{short} = {value}" for short, (_, value) in sorted(vocab.expanded.items()))
        note = f"{note} Read from your table headers: {read_as}. If one is wrong, name it in {aliases.FILE}.".strip()
    section.update(versions=pickable, runs=list(runs), note=note)
    return section, items, records


def _record(rec):
    return {"file": rec.file, "row": rec.row, "column": rec.column, "value": rec.value, "labels": rec.labels,
            "derived": rec.derived}


def number_section(items, skipped, warnings, names=None):
    claims = []
    for file, r in items:
        c, prose = r.claim, r.claim.kind == "prose"
        claims.append({"file": file, "line": c.line, "text": c.num.raw, "kind": c.kind, "verdict": r.verdict,
                       "reason": r.reason, "context": c.sentence, "derived": r.derived,
                       "start": c.num.start if prose else None, "cell": "" if prose else c.scopes[0][0],
                       "caption": "" if prose else c.scopes[1][0],
                       "sources": [_record(s) for s in r.sources], "expected": [_record(s) for s in r.expected]})
    return {"counts": {v: sum(c["verdict"] == v for c in claims) for v in NUMBER_ORDER},
            "not_checked": len(skipped), "not_checked_examples": skipped[:15],
            "aliases": names or {}, "warnings": list(dict.fromkeys(warnings)), "claims": claims}


# ---- both

def combine(name, citations=None, numbers=None, not_run=None, canned=False):
    """not_run says why a missing section is missing, so that it can never look like a pass."""
    report = {"tool": f"citeplumb {__version__}", "input": name, "example": canned,
              "citations": citations, "numbers": numbers, "not_run": not_run or {}}
    report["totals"] = totals(report)
    report["status"] = status(report)
    return report


def totals(report):
    out = {"bad": 0, "warn": 0, "unsure": 0, "good": 0}
    for part in ("citations", "numbers"):
        for verdict, n in ((report[part] or {}).get("counts") or {}).items():
            out[LEVEL[verdict]] += n
    return out


def status(report):
    """clean only if something was checked, everything passed, and nothing was left out along the way."""
    t = report["totals"]
    if t["bad"] or t["warn"]:
        return "problems"
    warned = any(report[p] and report[p]["warnings"] for p in ("citations", "numbers"))
    return "unsettled" if t["unsure"] or warned or not t["good"] else "clean"


EXIT = {"clean": 0, "problems": 1, "unsettled": 2}
