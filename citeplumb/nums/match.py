"""Decide where each claimed number came from. Deterministic and conservative."""
import itertools
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field, replace

from . import terms
from .align import align

TRACED, AMBIGUOUS, WRONG, NOT_FOUND = "traced", "ambiguous", "wrong context", "not found"

DELTA_AFTER = re.compile(
    r"^(?:\s*|-(?=points?\b))(?:percentage[\s-]+points?|points?\b|pp\b|(?:relative\s+)?(?:improvement|gain|reduction|increase|"
    r"decrease|drop|speedup|higher|lower|better|worse|more|fewer|faster|slower))", re.I)
DELTA_BEFORE = re.compile(
    r"(?:\bby|improvement of|gain of|reduction of|increase of|decrease of|drop of|margin of)\s*(?:about|roughly|nearly|only)?\s*$", re.I)
POINTS = re.compile(r"[\s-]*(?:percentage[\s-]+)?(?:points?\b|pp\b)", re.I)
RELATIVE = re.compile(r"\brelative\b(?!\s+to\b)", re.I)
# what stands before the side that a change is measured from
BASE = re.compile(r"(?:\b(?:over|than|compared (?:to|with)|against|versus|vs\.?|relative to|from|beats?|beating|"
                  r"outperform\w*)\s+)(?:the\s+|our\s+|a\s+)?$", re.I)
CHANGE = re.compile(r"\s*\b(?P<word>improv\w*|gain\w*|better|outperform\w*|beats?|worse|speedup|increas\w*|rais\w*|"
                    r"higher|more|boost\w*|decreas\w*|reduc\w*|lower\w*|drop(?:s|ped)?\b|fewer|less)", re.I)
CHANGE_NEXT = re.compile(r"\s*(?:(?:percentage[\s-]+)?points?|pp|relative)" + CHANGE.pattern, re.I)
DECOYS = 3      # this many of the ten nearby values matching as well means the match is not distinctive
RUN_FIELD = re.compile(r"(run|key)\d+")
SKIP_FIELDS = {"stat"} | terms.REPEAT_FIELDS
# fields with rules of their own
KNOWN_FIELDS = {"method", "dataset", "metric", "split", "stat"} | terms.ID_FIELDS


@dataclass
class Result:
    claim: object
    verdict: str
    reason: str
    sources: list = field(default_factory=list)    # where the value is
    expected: list = field(default_factory=list)   # what the context points to instead
    derived: str = ""


class Vocabulary:
    """Every field value seen in the results, with a pattern to find it in text."""

    def __init__(self, records, aliases=None):
        self.aliases = aliases = {terms.norm(name): phrases for name, phrases in (aliases or {}).items()}
        self.expanded = {}              # abbreviation in the paper -> (field, value), see read_abbreviations
        # splits are known words even if the results never use them ('test' vs a val-only file)
        self.patterns = {("split", s): [terms.term_pattern(k) for k, v in terms.SPLITS.items() if v == s]
                         for s in ("val", "test")}
        for r in records:
            for f, v in r.facets.items():
                extra = aliases.get(v, []) if f not in ("metric", "split") else []
                if f in SKIP_FIELDS or terms.norm(f) in terms.ID_FIELDS or (f, v) in self.patterns:
                    continue
                if f == "metric":
                    names = terms.METRICS.get(v, [r.labels.get(f, v)])
                elif f == "split":
                    names = [k for k, s in terms.SPLITS.items() if s == v] or [v]
                else:
                    names = [r.labels.get(f, v)]
                    if v in ("ours", "proposed"):
                        names += terms.OURS
                if f != "metric" and len(v) < 2 or v.isdigit():
                    names = []      # too short to look for, but it may have an alias
                if names or extra:
                    self.patterns[(f, v)] = [p for p in map(terms.term_pattern, [*names, *extra]) if p]
        # one name at several folder depths or key positions is one name, not several demands: it stands for the
        # position most records use, and the others are left for _gap to ask about
        uses = Counter((f, v) for r in records for f, v in r.facets.items() if RUN_FIELD.fullmatch(f))
        usual = {}
        for f, v in sorted(self.patterns):
            if RUN_FIELD.fullmatch(f) and uses[f, v] > uses[usual.get(v), v]:
                usual[v] = f
        self.patterns = {(f, v): p for (f, v), p in self.patterns.items() if not RUN_FIELD.fullmatch(f) or usual[v] == f}
        # a "name" field with hundreds of values is a timestamp or an id, not something prose names
        sizes = Counter(f for f, _ in self.patterns)
        self.patterns = {k: p for k, p in self.patterns.items() if sizes[k[0]] <= 200 or k[1] in aliases}

    def read_abbreviations(self, claims):
        """Table headers such as CA, CH, AD: when three or more in one table each begin exactly one name of the same
        field, read them as those names. Matched in capitals only, so "he" in a sentence stays a word."""
        tables = {}
        for c in claims:
            if c.kind == "table" and " | " in c.scopes[0][0]:
                for cell in c.scopes[0][0].split(" | ", 1):
                    short = re.sub(r"\\[a-zA-Z]+|[{}]|\([^)]*\)", " ", cell).strip()
                    if re.fullmatch(r"[A-Z]{2,4}", short) and not self.mentions(short, 0):
                        tables.setdefault(c.scopes[1][0], set()).add(short)
        known = {}
        for f, v in self.patterns:
            if f not in ("metric", "split"):
                known.setdefault(f, set()).add(v)
        for shorts in tables.values():
            for f, values in known.items():
                found = {s: [v for v in values if v.startswith(s.lower()) and v != s.lower()] for s in shorts}
                found = {s: v[0] for s, v in found.items() if len(v) == 1}
                if len(set(found.values())) >= 3:
                    self.expanded.update({s: (f, v) for s, v in found.items()})
        for short, key in self.expanded.items():
            pattern = re.compile(rf"(?<![A-Za-z0-9]){short}(?![A-Za-z0-9])")
            if pattern.pattern not in {p.pattern for p in self.patterns[key]}:
                self.patterns[key] = [*self.patterns[key], pattern]

    def mentions(self, text, pos):
        """field -> {value: distance to the number} for names found in text."""
        hits = []
        for (f, v), pats in self.patterns.items():
            for p in pats:
                for m in p.finditer(text):
                    hits.append((m.start(), m.end(), f, v))
        found = {}
        for a, b, f, v in hits:
            # drop a hit swallowed by a longer name of the same field ('bert' inside 'distil-bert'). Folder names,
            # keys and metrics only the files know are also dropped inside another field's name: the 'lr' of 'mlp-lr'
            weak = RUN_FIELD.fullmatch(f) or f == "metric" and v not in terms.METRICS
            if any((g == f or weak) and c <= a and b <= d and d - c > b - a for c, d, g, _ in hits):
                continue
            dist = min(abs(pos - a), abs(pos - b))
            cur = found.setdefault(f, {})
            cur[v] = min(dist, cur.get(v, dist))
        return found

    def follows(self, lead, text, field, value):
        """Does this name come right after something the lead pattern matches?"""
        return any(lead.search(text[:m.start()]) for p in self.patterns.get((field, value), ()) for m in p.finditer(text))

    def context(self, claim):
        """Narrowest scope that names a field wins."""
        ctx = {}
        for i, (text, pos) in enumerate(claim.scopes):
            found = self.mentions(text, pos)
            # the previous sentence only helps with what is being talked about
            if claim.kind == "prose" and i == 2:
                found = {f: v for f, v in found.items() if f in ("dataset", "metric") and len(v) == 1}
            for f, values in found.items():
                if f not in ctx:
                    # several names in one sentence, none in the clause: don't guess which applies
                    listed = claim.kind == "prose" and claim.scopes[0][0] == claim.scopes[1][0]
                    if claim.kind == "prose" and (i == 1 or (i == 0 and listed
                            and re.search(r"\brespectively\b|\d%?,?\s+and\s+\d", text))) and len(values) > 1:
                        ctx[f] = None
                    else:
                        ctx[f] = set(values)
        return {f: v for f, v in ctx.items() if v}


def _scales(claim, rec, percent_context):
    """Factors that may turn the recorded value into the written one."""
    num = claim.num
    rate = rec.facets.get("metric") in terms.RATE_METRICS
    out = [1.0]
    if abs(rec.value) <= 1 and (num.percent or (rate and abs(num.value) > 1) or percent_context):
        out.append(100.0)
    if not num.percent and rate and abs(num.value) <= 1 and abs(rec.value) > 1:
        out.append(0.01)
    if rec.value < 0 and rec.facets.get("metric") == "score":    # a loss kept as a score, so that higher is better
        out += [-s for s in out]
    return out


def _close(value, num):
    return abs(value - num.value) <= num.half_unit * (1 + 1e-9) + 1e-12


def _value_match(claim, rec, percent_context):
    return any(_close(rec.value * s, claim.num) for s in _scales(claim, rec, percent_context))


def _score(rec, ctx):
    """(number of context fields the record agrees with, fields it contradicts)."""
    support, conflicts = 0, []
    for f, allowed in ctx.items():
        v = rec.facets.get(f)
        if v is None:
            continue
        if v in allowed:
            support += 1
        else:
            conflicts.append(f)
    return support, conflicts


def _identity(rec):
    return tuple(sorted((f, v) for f, v in rec.facets.items()
                        if not RUN_FIELD.fullmatch(f) or "method" not in rec.facets))


def _place(rec):
    """What a record and the average over its repeats have in common."""
    rest = () if rec.series else tuple(sorted((k, v) for k, v in rec.facets.items() if k not in terms.REPEAT_FIELDS))
    return rec.series or rec.file, rec.column, rest


def _same_thing(records):
    """True if the records all describe one measurement (e.g. repeated in a log and a CSV)."""
    seen = {}
    for r in records:
        for f, v in _identity(r):
            if seen.setdefault(f, v) != v:
                return False
    columns = {(r.file, r.column) for r in records}
    return len(columns) == len({f for f, _ in columns}) and len({r.row for r in records}) <= len(columns)


class Pool(list):
    """Every recorded value, with the look-ups that would otherwise scan all of them once per number."""

    def __init__(self, records):
        super().__init__(r for r in records if r.facets.get("stat") is None)
        self.order = sorted(range(len(self)), key=lambda i: self[i].value)
        self.values = [self[i].value for i in self.order]
        self._series, self._expected, self._kinds = None, {}, {}

    def near(self, claim, percent_context):
        """The records whose value is written as this number, in the order they were read."""
        num, found = claim.num, set()
        for scale in (1.0, 100.0, 0.01, -1.0, -100.0, -0.01):     # every factor _scales may give
            reach = (num.half_unit * 1.001 + 1e-9) / scale
            reach = abs(reach)
            low = bisect_left(self.values, num.value / scale - reach)
            found.update(self.order[low:bisect_right(self.values, num.value / scale + reach)])
        return [self[i] for i in sorted(found) if _value_match(claim, self[i], percent_context)]

    def series(self, rec):
        """The rows that share rec's place: the same file and column, or the same spot in sibling run folders."""
        if self._series is None:
            self._series = {}
            for r in self:
                self._series.setdefault((r.series or r.file, r.column), []).append(r)
        return self._series[rec.series or rec.file, rec.column]

    def agreeing(self, ctx):
        key = frozenset((f, frozenset(v)) for f, v in ctx.items())
        if key not in self._expected:
            self._expected[key] = _expected(self, ctx)
        return self._expected[key]

    def kinds(self, field, metric):
        """How many different values of a field this metric has."""
        if (field, metric) not in self._kinds:
            self._kinds[field, metric] = len(
                {r.facets[field] for r in self if field in r.facets and r.facets.get("metric") == metric})
        return self._kinds[field, metric]


def _expected(records, ctx):
    """Records that agree with everything the context names (needs a metric and one more field)."""
    if "metric" not in ctx or len(ctx) < 2:
        return []
    out = []
    for r in records:
        support, conflicts = _score(r, ctx)
        if not conflicts and support == len(ctx) and r.facets.get("stat") is None:
            out.append(r)
    return out


def _distinctive(num, matches):
    """False if several nearby made-up values would match too, so that a match says little."""
    unit = 2 * num.half_unit
    decoys = [num.value + k * unit for k in range(-10, 11, 2) if k and (num.value + k * unit) * num.value > 0]
    return sum(bool(matches(replace(num, value=v))) for v in decoys) < DECOYS


def _direction(claim, sent, pos, metric):
    """+1 if the text says the first-named side has the higher value, -1 lower, 0 unclear."""
    after = CHANGE.match(sent, pos + len(claim.num.raw)) or CHANGE_NEXT.match(sent, pos + len(claim.num.raw))
    cue = after or max(CHANGE.finditer(sent, 0, pos), key=lambda m: m.start(), default=None)
    if not cue:
        return 0
    word = cue["word"].lower()
    if re.match(r"improv|gain|better|outperform|beat|worse|speedup", word):
        good = -1 if metric in terms.LOWER_IS_BETTER else 1 if metric in terms.METRICS else 0
        return -good if word == "worse" else good
    return 1 if re.match(r"increas|rais|higher|more|boost", word) else -1


def _options(claim, hi, lo, percent_context, points, relative):
    """[(value, how)] for the numbers this pair can give. hi and lo by size."""
    num, diff = claim.num, abs(hi.value - lo.value)
    metric = hi.facets.get("metric")
    out = []
    if not relative:
        if points or num.percent:
            if metric in terms.METRICS and metric not in terms.RATE_METRICS:
                scales = [1.0] if points else []        # 3 ms less is not "3%"
            else:
                scales = [100.0] if abs(hi.value) <= 1 else [1.0]
        else:
            scales = _scales(claim, hi, percent_context)
        out += [(diff * s, "difference") for s in scales]
    if not points and lo.value and hi.value:
        out += [(diff / abs(lo.value) * 100, "relative change"), (diff / abs(hi.value) * 100, "relative reduction")]
        if not num.percent and not relative:
            out.append((abs(hi.value / lo.value), "ratio"))
    return out


def _pairs(claim, records, ctx, vocab, percent_context, sent, pos):
    """Every pair of results the text could be comparing: [(support, settled, fits, options, hi, lo)]."""
    groups = {}
    for r in records:
        if r.facets.get("stat") or "metric" not in r.facets or terms.REPEAT_FIELDS & r.facets.keys():
            continue
        for f, v in r.facets.items():
            if f in ("metric", "split") or f in terms.ID_FIELDS:
                continue
            rest = tuple(sorted((k, w) for k, w in r.facets.items() if k != f))
            groups.setdefault((f, rest), {})[v] = r
    points = bool(POINTS.match(sent, pos + len(claim.num.raw))) and not claim.num.percent
    relative = bool(RELATIVE.search(sent))
    bases = {f: {v for v in named if vocab.follows(BASE, sent, f, v)} for f, named in ctx.items()}
    out = []
    for (f, rest), by_value in groups.items():
        # ponytail: more than 60 runs in one group are not compared pairwise; index by value if that is ever needed
        if len(by_value) > 60 or any(k != f and k in ctx and w not in ctx[k] for k, w in rest):
            continue
        named, base = ctx.get(f, set()), bases.get(f, set())
        if not base and any(bases.values()):       # "over the baseline" compares methods, not datasets
            continue
        direction = _direction(claim, sent, pos, dict(rest)["metric"])
        for va, vb in itertools.combinations(sorted(by_value), 2):
            sides = {va, vb} & named
            if named and not sides or base and len(named) > 1 and len(sides) < 2 or va == vb:
                continue
            a, b = by_value[va], by_value[vb]
            hi, lo, vhi, vlo = (a, b, va, vb) if abs(a.value) >= abs(b.value) else (b, a, vb, va)
            if hi.value == lo.value:
                continue
            # what the text measures from, if it says so; a lone name without "over" or "than" is the subject
            start = next(iter(base & sides)) if len(base & sides) == 1 else \
                ({va, vb} - sides).pop() if len(sides) == 1 else None
            fits = not (start and direction and (start == vlo) != (direction > 0))
            options = _options(claim, hi, lo, percent_context, points, relative)
            if start:
                wrong = "relative reduction" if start == vlo else "relative change"
                options = [o for o in options if o[1] != wrong]
            settled = len(sides) == min(2, len(named)) and (f != "dataset" or len(named) > 1)
            support = sum(1 for k, w in rest if w in ctx.get(k, ())) + len(sides)
            out.append((support, settled, fits, options, hi, lo))
    return out


def _match_change(claim, records, ctx, vocab, percent_context, sent, pos):
    """A difference, relative change or ratio between two results that differ in one field."""
    pairs = _pairs(claim, records, ctx, vocab, percent_context, sent, pos)

    def matches(num):
        return [(p, how) for p in pairs for value, how in p[3] if _close(value, num)]

    found = matches(claim.num)
    if not found:
        return Result(claim, NOT_FOUND, "reads as a difference or improvement; no pair of results it could mean gives it")
    ok = [m for m in found if m[0][1] and m[0][2]]
    best = max(p[0] for p, _ in ok or found)
    top = [m for m in ok or found if m[0][0] == best]
    (_, settled, fits, _, hi, lo), kind = top[0]
    how = f"{kind} of {hi.value:g} and {lo.value:g}"

    def unsure(reason):
        return Result(claim, AMBIGUOUS, reason, [hi, lo], derived=how)

    if not ok:
        return unsure(f"it is the {how}, but the text says it went the other way" if not fits
                      else f"it is the {how}, but the text does not say that these two are compared")
    if len({tuple(sorted(_identity(r) for r in (p[4], p[5]))) for p, _ in top}) > 1:
        return unsure(f"could be derived several ways, e.g. {how}")
    changed = {f for f in hi.facets if hi.facets[f] != lo.facets.get(f)}
    if not any(f in ctx for f in changed) and len({(id(p[4]), id(p[5])) for p in pairs if p[1]}) > 1:
        return unsure(f"it is the {how}, but the text does not say which results are compared")
    if gap := _gap([hi, lo], ctx, records, lambda r: r.value in (hi.value, lo.value), changed):
        return unsure(gap)
    if reason := _one_of_many(claim, hi, records, percent_context) if terms.ID_FIELDS & hi.facets.keys() else "":
        return unsure(reason)
    if not _distinctive(claim.num, matches):
        return unsure(f"it is the {how}, but so many results could be compared that several nearby values would match too")
    return Result(claim, TRACED, f"derived: {how}", [hi, lo], derived=how)


def _gap(top, ctx, pool, agrees, skip=()):
    """What keeps the text from settling on these results, or ""."""
    # an unrecorded split is the normal case for a results table
    missing = [f for f in ctx if f != "split" and all(f not in r.facets for r in top)]
    if missing:
        named = dict.fromkeys("the file or key the text names" if RUN_FIELD.fullmatch(f) else f for f in missing)
        return f"the matching result does not record {', '.join(named)}"
    metric = top[0].facets.get("metric")
    # only of a result that has one: a count of wins over a group of datasets is not about any single dataset
    unnamed = [f for f in ("method", "dataset") if f not in ctx and f not in skip
               and any(f in r.facets for r in top) and pool.kinds(f, metric) > 1]
    if unnamed:
        return f"the text does not say which {' or '.join(unnamed)} this is"
    support = min(_score(r, ctx)[0] for r in top)
    # run folders, and columns such as "config" that split one method and dataset into several results
    for f in [f for f in top[0].facets if (RUN_FIELD.fullmatch(f) or f not in KNOWN_FIELDS) and f not in ctx
              and f not in skip]:
        if all(f in r.facets for r in top):
            here = {r.facets[f] for r in top}
            for r in pool:
                if (f in r.facets and r.facets[f] not in here and r.facets.get("metric") == metric and not agrees(r)
                        and _score(r, ctx)[0] >= support and not _score(r, ctx)[1]):
                    return (f"the text does not say which run or file this is: {top[0].labels[f]} has this value, "
                            f"{r.labels[f]} has another")
    return ""


def _one_of_many(claim, rec, pool, percent_context):
    """Why matching this one row of a series (every epoch, every seed, every log line) says little, or ""."""
    steps = [f for f in rec.facets if f in terms.ID_FIELDS]
    series = pool.series(rec)
    if not rec.series:      # in sibling run folders fields such as a duration differ, so the place alone says it
        series = [r for r in series if r.facets.keys() == rec.facets.keys()
                  and all(r.facets[k] == v for k, v in rec.facets.items() if k not in steps)]
    if not steps:
        lucky = not _distinctive(claim.num, lambda num: any(
            _value_match(replace(claim, num=num), r, percent_context) for r in series))
        return "one of many rows that nothing tells apart has this value, but several nearby values are there too" if lucky else ""
    text = claim.scopes[1][0] if claim.kind == "prose" else " ".join(t for t, _ in claim.scopes)
    unnamed = [f for f in steps if not re.search(rf"\b{f}s?\W{{0,3}}{re.escape(rec.facets[f])}\b|"
                                                 rf"\b{re.escape(rec.facets[f])}(?:st|nd|rd|th)?[\s-]+{f}", text, re.I)]
    if not unnamed or all(r.value == rec.value for r in series):
        return ""
    best = min if rec.facets.get("metric") in terms.LOWER_IS_BETTER else max
    if set(unnamed) <= terms.STEP_FIELDS and (rec is series[-1] or rec.value == best(r.value for r in series)):
        return ""       # a run is known by its last or its best step
    return f"this is one of {len(series)} values for this result, and the text does not say which {' or '.join(unnamed)} it is"


def _longer_version(claim, scored, ctx):
    """The name of a version the value is under that only adds to the one demanded, in a word the text itself uses:
    "default_ensemble" for "default" in a table about ensembles. Or None."""
    said = terms.norm(" ".join(text for text, _ in claim.scopes))
    for rec, _, conflicts in scored:
        if not conflicts or set(conflicts) & {"dataset", "split", "metric"}:
            continue
        if all(any(rec.facets[f].startswith(w) and len(rec.facets[f]) > len(w) and rec.facets[f][len(w):] in said
                   for w in ctx[f]) for f in conflicts):
            return "/".join(rec.labels.get(f, rec.facets[f]) for f in sorted(conflicts))
    return None


def match_claim(claim, pool, vocab):
    ctx = vocab.context(claim)
    percent_context = any("%" in text for text, _ in claim.scopes[:1]) or claim.num.percent
    if claim.std:
        hits = [r for r in pool.records if _value_match(claim, r, percent_context)
                and (r.facets.get("stat") == "std" or "std" in r.column.lower())
                and not _score(r, {k: v for k, v in ctx.items() if k != "metric"})[1]]
        if hits and _same_thing(hits[:1]) and len({_identity(r) for r in hits}) == 1:
            return Result(claim, TRACED, "standard deviation matches", hits[:3], derived=hits[0].derived)
        if hits:
            return Result(claim, AMBIGUOUS, "several spreads have this value", hits[:5])
        return Result(claim, NOT_FOUND, "no matching standard deviation in the results")

    candidates = pool.near(claim, percent_context)

    text, pos = claim.scopes[0]
    sent, spos = claim.scopes[1] if claim.kind == "prose" else (text, pos)
    delta = claim.kind == "prose" and bool(
        DELTA_AFTER.search(sent[spos + len(claim.num.raw):]) or DELTA_BEFORE.search(sent[:spos]))
    if claim.kind == "table" and re.search(r"Δ|\\Delta|delta|improv|gain|diff", text, re.I):
        delta = True
    if delta:
        # both sides of a comparison may be named anywhere in the sentence
        wide = dict(ctx)
        for f, values in vocab.mentions(sent, spos).items():
            wide[f] = set(values)
        return _match_change(claim, pool, wide, vocab, percent_context, sent, spos)

    expected = pool.agreeing(ctx)
    if not candidates:
        return Result(claim, NOT_FOUND, "no result rounds to this value", expected=expected[:5])

    after = sent[spos + len(claim.num.raw):] if claim.kind == "prose" else text
    if re.search(r"(±|\+/-)", after[:12] if claim.kind == "prose" else after):
        # "x ± y" is a summary over repeats, not one of the repeats
        candidates = [r for r in candidates if r.derived] or candidates

    def accuse(reason, *sources):
        """Wrong only when the text says which result it means; otherwise the right one may be elsewhere."""
        metric = next(iter(ctx["metric"])) if len(ctx.get("metric", ())) == 1 else candidates[0].facets.get("metric")
        open_ = [f for f in ("method", "dataset") if f not in ctx and pool.kinds(f, metric) > 1]
        if open_:
            return Result(claim, AMBIGUOUS, f"the text does not say which {' or '.join(open_)} this is, and may be a "
                          "summary the results do not hold", *sources)
        if longer := _longer_version(claim, scored, ctx):
            return Result(claim, AMBIGUOUS, f"{reason}; it is there under {longer}, which the text may mean", *sources)
        return Result(claim, WRONG, reason, *sources)

    scored = [(r, *_score(r, ctx)) for r in candidates]
    clean = [(r, s) for r, s, c in scored if not c]
    full = [r for r, s in clean if ctx and s == len(ctx)]
    if expected and not full:
        return accuse("the results named by this context have a different value", candidates[:5], expected[:5])
    if not clean:
        fields = sorted({f for _, _, c in scored for f in c})
        wanted = ", ".join(f"{f}={'/'.join(sorted(ctx[f]))}" for f in fields)
        return accuse(f"value exists, but not for {wanted}", candidates[:5], expected[:5])
    best = max(s for _, s in clean)
    top = [r for r, s in clean if s == best]
    if best == 0:
        return Result(claim, AMBIGUOUS, "value exists, but nothing in the context says it is this result", top[:5])
    # an average over run folders speaks for the runs that happen to print the same as it
    means = {_place(r) for r in top if r.derived}
    top = [r for r in top if r.derived or _place(r) not in means]
    if not _same_thing(top):
        return Result(claim, AMBIGUOUS, f"{len(top)} different results fit this context", top[:5])
    if gap := _gap(top, ctx, pool, lambda r: _value_match(claim, r, percent_context)):
        return Result(claim, AMBIGUOUS, gap, top[:5])
    reasons = [_one_of_many(claim, r, pool, percent_context) for r in top]
    if all(reasons):
        return Result(claim, AMBIGUOUS, reasons[0], top[:5])
    return Result(claim, TRACED, "value and context agree", top[:3], derived=top[0].derived)


def unnamed_versions(claims, records, vocab):
    """Names that tell apart several values for one method, dataset, metric and split, none of which the paper uses.

    Typically default, tuned and ensemble runs sitting together. Returns {field: {name, ...}}.
    """
    named = {(f, v) for text, pos in {s for c in claims for s in c.scopes}
             for f, values in vocab.mentions(text, pos).items() for v in values}
    groups = {}
    for r in records:
        if r.facets.get("stat") or "metric" not in r.facets or terms.REPEAT_FIELDS & r.facets.keys():
            continue
        keys = {f: v for f, v in r.facets.items() if f not in SKIP_FIELDS and f not in terms.ID_FIELDS}
        # twice: with every column, and with only names and folders, because in run folders the other columns
        # describe the run (its program, how long it took) and differ along with it
        folders = {f: v for f, v in keys.items() if f in KNOWN_FIELDS or RUN_FIELD.fullmatch(f)}
        for view in (keys, folders) if len(folders) < len(keys) else (keys,):
            for f, v in view.items():
                if f not in KNOWN_FIELDS:
                    rest = tuple(sorted((k, w) for k, w in view.items() if k != f))
                    groups.setdefault((f, r.column, rest), {})[v] = (r.value, r.labels.get(f, v))
    out = {}
    for (f, _, _), by_value in groups.items():
        if any(v.isdigit() for v in by_value):      # class numbers, layer counts and the like are not versions
            continue
        if len({value for value, _ in by_value.values()}) > 1 and not any((f, v) in named for v in by_value):
            out.setdefault(f, set()).update(label for _, label in by_value.values())
    return out


def _other_units(results, pool, vocab):
    """A whole column missing as written, but there at another power of ten, is a matter of units: leave it open."""
    columns = {}
    for r in results:
        if r.claim.kind == "table" and " | " in r.claim.scopes[0][0]:
            columns.setdefault((r.claim.scopes[1][0], r.claim.scopes[0][0].split(" | ", 1)[1]), []).append(r)
    for cells in columns.values():
        missing = [r for r in cells if r.verdict in (NOT_FOUND, WRONG)]
        if len(missing) < 4 or 4 * len(missing) < 3 * len(cells):
            continue
        for power in (-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6):
            there = 0
            for r in missing:
                num = r.claim.num
                scaled = replace(num, value=num.value * 10.0 ** -power, decimals=num.decimals + power)
                ctx = vocab.context(r.claim)        # only where this row and column point, or nothing is shown
                there += any(not _score(rec, ctx)[1] for rec in pool.near(replace(r.claim, num=scaled), False))
            if 4 * there >= 3 * len(missing):
                for r in missing:
                    r.verdict, r.reason = AMBIGUOUS, ("nothing in this column is in the results as written, but most of "
                                                      f"it is there times 10^{power}: check the units")
                break


def match_all(claims, records, aliases=None, vocab=None):
    vocab = vocab or Vocabulary(records, aliases)
    pool = Pool(records)
    pool.records = records      # spreads are matched against the std rows too
    vocab.read_abbreviations(claims)
    results = [match_claim(c, pool, vocab) for c in claims]

    contexts = {}

    def eligible(claim, rec):
        if id(claim) not in contexts:
            contexts[id(claim)] = vocab.context(claim)
        ctx = contexts[id(claim)]
        return all(rec.facets.get(f) is None or rec.facets[f] in ctx[f] for f in ("split", "metric", "dataset")
                   if f in ctx and (f != "metric" or rec.facets.get(f) in terms.METRICS))

    def matches(claim, rec):
        return _value_match(claim, rec, claim.num.percent)

    for i, (agrees, rec, count, kind, doubt) in align(claims, pool, vocab, matches, eligible).items():
        place, old = f"{rec.file} {rec.row}", results[i]
        if agrees is None:
            if old.verdict != NOT_FOUND:
                results[i] = Result(claims[i], AMBIGUOUS, doubt, old.sources or [rec])
        elif agrees:
            if old.verdict != TRACED:
                results[i] = Result(claims[i], TRACED, f"{count} numbers of this {kind} sit together at {place}, "
                                    "this one among them", [rec], derived=rec.derived)
        elif old.verdict == TRACED:      # two readings of the results disagree: neither confirm nor accuse
            results[i] = Result(claims[i], AMBIGUOUS, f"{old.reason}, but the rest of this {kind} comes from {place}, "
                                f"which has {rec.value:g} here", old.sources + [rec])
        else:
            results[i] = Result(claims[i], WRONG, f"the rest of this {kind} comes from {place}, which has {rec.value:g} "
                                "here", [rec], [rec])
    _other_units(results, pool, vocab)
    return results
