"""Check a table row (or column) as a whole.

Where most of its numbers sit together in the results is where all of them should come from. This holds up when the
paper's labels are not the files' ("< 81" for "81", "MI" for "microsoft"), and it singles out the one number that does
not belong. Only the other side's names (the column headers, for a row) have to be recognised.
"""
import re

from . import terms

MIN_AGREE = 4       # numbers of one row that must sit together before it says anything
MAX_HITS = 3000     # a value this common is no evidence


def _clean(header):
    return re.sub(r"\\[a-zA-Z]+(\[[^\]]*\])?|\([^)]*\)", " ", header).replace("{", " ").replace("}", " ")


def _compound(text, value, named):
    """True if the label only has `value` as part of a hyphenated name: "MLP-LR" is not "MLP".
    named: the other words the user says the paper uses for this value."""
    for word in re.findall(r"[\w+]+(?:-[\w+]+)+", text):
        if terms.norm(word) not in {value, *named} and value in (terms.norm(part) for part in word.split("-")):
            return True
    return False


def _against(label, place, vocab):
    """The value of the place that the line's own label says it is not, or None."""
    text = _clean(label)
    said = vocab.mentions(text, 0)
    for field, value in place:
        if field in ("metric", "split"):
            continue
        named = {terms.norm(phrase) for phrase in vocab.aliases.get(value, [])}
        if field in said and value not in said[field] or _compound(text, value, named):
            return value
    return None


def _names(header, vocab):
    """What a header may be called in the results: field values it mentions, and itself."""
    text = _clean(header)
    found = {v for values in vocab.mentions(text, 0).values() for v in values} | ({terms.norm(text)} - {""})
    return {v for v in found if not any(v != w and v in w for w in found)}      # "weasel v2" is not also "weasel"


def _views(rec):
    """Which of a record's fields tell rows apart: all of them. In JSON run files, also only names, folders and keys,
    because the other strings there (the program, say) describe one run and differ with it. Never in a table, where
    that would merge its rows."""
    keep = {k: v for k, v in rec.facets.items() if k not in terms.REPEAT_FIELDS and k != "stat"}
    folders = {k: v for k, v in keep.items() if k in ("method", "dataset", "metric", "split") or re.fullmatch(r"(run|key)\d+", k)}
    return (keep, folders) if rec.row.startswith("$.") or rec.series and len(folders) < len(keep) else (keep,)


def _keys(rec, field):
    """The places rec belongs to, if `field` is what runs along the row."""
    for n, view in enumerate(_views(rec)):
        rest = tuple(sorted((k, v) for k, v in view.items() if k != field))
        yield field, n, _path(rec, view.get(field)), rec.column, rest


def _path(rec, value):
    """Where rec is kept, with the folder named after `value` blanked: sibling run folders are one place."""
    return "/".join("*" if terms.norm(part) == value else part for part in (rec.series or rec.file).split("/"))


def _where(rec):
    """What a record and the average over its repeats have in common."""
    rest = () if rec.series else tuple(sorted((k, v) for k, v in rec.facets.items() if k not in terms.REPEAT_FIELDS))
    return rec.series or rec.file, rec.column, rest


def _in_other_units(num, value):
    """The stored value at another power of ten is the same result, printed differently: no contradiction."""
    return any(abs(abs(value) * 10.0 ** p - num.value) <= num.half_unit * 1.001 for p in range(-6, 7) if p)


def _named_elsewhere(label, path, others):
    """A folder of the matched place that another line of the table names and this one does not, or None.

    Folders say what varies ("one_blob_evaluation"), even where no name in the paper matches the other variant's folder.
    """
    for part in path.split("/"):
        stem = terms.norm(re.sub(r"([_-](evaluation|eval|tuning|ensemble([_-]\d+)?))+$", "", part.rsplit(".", 1)[0]))
        if len(stem) >= 4 and stem not in label and any(stem in other for other in others):
            return part
    return None


def align(claims, pool, vocab, matches, eligible):
    """{index of claim: (outcome, record at its place, how many agreed, "row"/"column", doubt)} for the table rows
    and columns that sit in one place. outcome is True (it is there), False (the place has something else) or None
    (the line's label and what the line matches do not go together, so nothing may be confirmed from it).

    matches(claim, record): is the record's value written as the claim's number?
    eligible(claim, record): does nothing the text says (split, metric) rule the record out?
    """
    lines, heads = {}, {}
    for i, c in enumerate(claims):
        if c.kind != "table" or c.std or " | " not in c.scopes[0][0]:
            continue
        row, col = c.scopes[0][0].split(" | ", 1)
        lines.setdefault(("row", c.line, row), []).append((i, col))
        heads.setdefault(("column", c.scopes[1][0], col), []).append((i, row))
    groups = [(key[0], key[2], cells) for key, cells in [*lines.items(), *heads.items()] if len(cells) >= MIN_AGREE]
    if not groups:
        return {}

    names, hits, places, columns, gathered = {}, {}, {}, {}, {}
    averaged = {_where(r) for r in pool if r.derived}

    def speaks(rec):
        """False for one repeat of something whose average is also there."""
        return not terms.REPEAT_FIELDS & rec.facets.keys() or _where(rec) not in averaged

    def cell_places(i, head):
        """place -> the records there that are both under this header and written as this number."""
        if (i, head) not in places:
            if i not in hits:
                found = [r for r in pool.near(claims[i], claims[i].num.percent) if speaks(r) and eligible(claims[i], r)]
                hits[i] = found if len(found) <= MAX_HITS else []
            if head not in names:
                names[head] = _names(head, vocab)
            out = {}
            for r in hits[i]:
                for f, v in r.facets.items():
                    if f not in ("metric", "split", "stat") and f not in terms.REPEAT_FIELDS and v in names[head]:
                        for key in _keys(r, f):
                            out.setdefault(key, []).append(r)
            places[i, head] = out
        return places[i, head]

    settled, landed = [], {}
    for kind, label, cells in groups:
        at = [cell_places(i, head) for i, head in cells]
        score = {}
        for n, found in enumerate(at):
            for key in found:
                score.setdefault(key, set()).add(n)
        if not score:
            continue
        best = max(len(v) for v in score.values())
        top = [k for k, v in score.items() if len(v) == best]
        values = {claims[cells[n][0]].num.value for n in score[top[0]]}
        # places in one file that hold the very same numbers (accuracy also saved as score) are one place
        covered = {(k[2], tuple(kv for kv in k[4] if kv[0] != "metric" and not kv[0].startswith("key")), tuple(sorted((n, round(at[n][k][0].value, 9)) for n in score[k]))) for k in top}
        if best < MIN_AGREE or len(values) < 3 or len(covered) > 1:
            continue
        # pool.series: the records of the same file and column, which is where the rest of the place is
        key, under = top[0], []
        sample = next(at[n][key][0] for n in score[key])
        if not columns:
            for r in pool:
                columns.setdefault(r.column, []).append(r)
        if key not in gathered:
            gathered[key] = [r for r in columns[sample.column]
                             if speaks(r) and key[0] in r.facets and key in _keys(r, key[0])]
        there = gathered[key]
        for n, (i, head) in enumerate(cells):
            if n in score[key]:
                under.append((i, True, at[n][key][0]))
                continue
            named = [r for r in there if r.facets[key[0]] in names[head]]
            if len({r.value for r in named}) == 1 and not (matches(claims[i], named[0])
                                                         or _in_other_units(claims[i].num, named[0].value)):
                under.append((i, False, named[0]))
        if best < 0.75 * len(under):
            continue
        other = _against(label, key[4], vocab)
        table = claims[cells[0][0]].scopes[1][0]
        others = {terms.norm(_clean(l)) for k, l, c in groups if k == kind and claims[c[0][0]].scopes[1][0] == table}
        other = other or _named_elsewhere(terms.norm(_clean(label)), key[2], others - {terms.norm(_clean(label))})
        doubt = other and f"this {kind} matches {other} in the results but is labelled {label.strip()!r}"
        landed.setdefault((kind, key), set()).add(terms.norm(_clean(label)))
        settled.append((kind, key, best, under, doubt))

    out = {}
    for kind, key, best, under, doubt in settled:
        if not doubt and len(landed[kind, key]) > 1:
            doubt = f"two {kind}s with different labels match the same results"
        for i, agrees, rec in under:
            new = (None if doubt else agrees, rec, best, kind, doubt)
            old = out.get(i)
            if old is None or new[0] is None:
                out[i] = new
            elif old[0] is None:
                continue
            elif old[0] != new[0] or new[0] and (old[1].file, old[1].row) != (rec.file, rec.row):
                out[i] = (None, rec, best, kind, "its row and its column point to different results")
            elif best > old[2]:
                out[i] = new
    return out
