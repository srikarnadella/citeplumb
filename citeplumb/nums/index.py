"""Index every number in a results directory together with its context."""
import csv
import json
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import terms
from .numbers import find_numbers

MAX_BYTES = 20_000_000


@dataclass
class Record:
    value: float
    file: str
    row: str
    column: str
    facets: dict = field(default_factory=dict)  # field -> normalised value
    labels: dict = field(default_factory=dict)  # field -> text as written
    derived: str = ""
    series: str = ""  # the same measurement in sibling run folders shares this

    def set(self, name, text):
        key = terms.norm(text)
        if not key:
            return
        if name == "split":
            key = terms.SPLITS.get(key, key)
        self.facets[name] = key
        self.labels[name] = str(text)

    def set_metric(self, name):
        metric, split = terms.split_metric(name)
        if metric:
            self.facets["metric"] = metric
            self.labels["metric"] = str(name)
        if split:
            self.set("split", split)

    def where(self):
        ctx = ", ".join(f"{k}={v}" for k, v in self.labels.items() 
                        if k != "metric" and not re.fullmatch(r"(run|key)\d+", k))
        s = f"{self.file} {self.row} [{self.column}]"
        if ctx:
            s += f" ({ctx})"
        return s + (f" <{self.derived}>" if self.derived else "")


def _to_float(s):
    s = str(s).strip()
    if clock := re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d(?:\.\d+)?)", s):     # a duration, in seconds
        return int(clock[1]) * 3600 + int(clock[2]) * 60 + float(clock[3])
    pct = s.endswith("%")
    s = s.rstrip("%").strip()
    if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    try:
        v = float(s)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return v / 100 if pct else v


def _record(value, file, row, column, pairs):
    r = Record(value, file, row, column)
    r.set_metric(column)
    for name, text in pairs:
        f = terms.field_name(name)
        if f == "metric":
            r.set_metric(text)
        elif f:
            if f in ("method", "dataset"):      # "data/adult" is the dataset adult
                text = str(text).rstrip("/").rsplit("/", 1)[-1]
            r.set(f, text)
    return r


SPREAD = re.compile(r"\s*([-+]?\d*\.?\d+)\s*(?:\(|±|\+/?-)\s*(\d*\.?\d+)\s*\)?\s*")


def _from_grid(rows, header, file):
    """A table with one label down the side and another, or the number of the repeat, across the top."""
    repeats = all(h.isdigit() for h in header[1:])
    out = []
    for n, row in enumerate(rows[1:], start=2):
        for head, cell in zip(header[1:], row[1:]):
            spread = SPREAD.fullmatch(cell)
            value = _to_float(spread[1] if spread else cell)
            if value is None:
                continue
            # repeats down the side of the folds are datasets; otherwise the other files say what the names are
            pairs = [("dataset", row[0]), ("fold", head)] if repeats else [("row", row[0]), ("col", head)]
            where = f"row {n}" + ("" if repeats else f", {head}")
            out.append(_record(value, file, where, "value", pairs))
            if repeats:
                out[-1].row = f"row {n}, fold {head}"
            if spread:
                out.append(_record(float(spread[2]), file, where, "value", [*pairs, ("stat", "std")]))
    return out


def _from_table(rows, file):
    skipped = next((k for k, row in enumerate(rows) if row), len(rows))     # blank lines before the header
    rows = rows[skipped:]
    if len(rows) < 2:
        return []
    first = rows[0][0].strip()
    if len(rows[0]) > 2 and (not first or first.endswith(":")):
        return _from_grid(rows, [h.strip() for h in rows[0]], file)
    header = [h.strip() or f"col{i}" for i, h in enumerate(rows[0])]
    out = []
    for n, row in enumerate(rows[1:], start=2 + skipped):
        cells = list(zip(header, row))
        pairs = [(h, c) for h, c in cells
                 if c.strip() and (_to_float(c) is None or terms.norm(h) in terms.ID_FIELDS)]
        labelled = {h for h, _ in pairs}
        for h, c in cells:
            v = _to_float(c)
            if v is not None and h not in labelled:
                out.append(_record(v, file, f"row {n}", h, pairs))
    return out


def _from_json(node, file, path, pairs, out, row=""):
    if isinstance(node, dict):
        here = list(pairs)
        for k, v in node.items():
            if isinstance(v, str) and _to_float(v) is None:
                here.append((k, v))
            elif terms.norm(k) in terms.ID_FIELDS and isinstance(v, (int, str)):
                here.append((k, v))
        for k, v in node.items():
            if terms.norm(k) in terms.ID_FIELDS:
                continue
            if isinstance(v, (dict, list)):
                # an intermediate key names a run/dataset/... ; depth keeps siblings comparable
                name = terms.norm(k)
                if name in ("results", "metrics", "scores", "runs"):
                    extra = []
                else:
                    extra = [("split" if name in terms.SPLITS else f"key{len(path)}", k)]
                _from_json(v, file, path + [str(k)], here + extra, out, row)
            else:
                _leaf(v, file, path + [str(k)], str(k), here, out, row)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, (dict, list)):
                _from_json(v, file, path + [str(i)], pairs, out, row)
            else:
                _leaf(v, file, path + [str(i)], path[-1] if path else "value", pairs, out, row)
    else:
        _leaf(node, file, path, "value", pairs, out, row)


def _leaf(v, file, path, column, pairs, out, row):
    if isinstance(v, bool) or v is None:
        return
    f = _to_float(v)
    if f is not None:
        where = (row + " " if row else "") + "$." + ".".join(path)
        out.append(_record(f, file, where, column, pairs))


KV = re.compile(r"([A-Za-z_][\w\-/.@]*)\s*[=:]\s*(\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?%?|[^\s,;|\]\[(){}]+)")


def _from_log(text, file):
    out = []
    for n, line in enumerate(text.splitlines(), start=1):
        pairs, metrics, spans = [], [], []
        for m in KV.finditer(line):
            key, val = m[1], m[2].rstrip(".")
            v = _to_float(val)
            spans.append(m.span())
            if v is None or terms.norm(key) in terms.ID_FIELDS:
                pairs.append((key, val))
            else:
                metrics.append((key, v))
        out.extend(_record(v, file, f"line {n}", k, pairs) for k, v in metrics)
        for num in find_numbers(line):
            if any(a <= num.start < b for a, b in spans):
                continue
            before = terms.words(line[:num.start])
            column = before[-1] if before and not before[-1].isdigit() else "value"
            value = num.value / 100 if num.percent else num.value
            out.append(_record(value, file, f"line {n}", column, pairs))
    return out


def _read_file(path, rel):
    suffix = path.suffix.lower()
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("larger than 20 MB")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if suffix in (".csv", ".tsv"):
        delim = "\t" if suffix == ".tsv" else ","
        return _from_table(list(csv.reader(text.splitlines(), delimiter=delim)), rel)
    out = []
    if suffix == ".json":
        _from_json(json.loads(text), rel, [], [], out)
        return out
    if suffix == ".jsonl":
        for n, line in enumerate(text.splitlines(), start=1):
            if line.strip():
                _from_json(json.loads(line), rel, [], [], out, f"line {n}")
        return out
    return _from_log(text, rel)


SUFFIXES = {".csv", ".tsv", ".json", ".jsonl", ".log", ".txt", ".out"}


def build_index(root, allow=None):
    """Return (records, warnings).

    allow(path) may leave a file out: None keeps it, "" skips it, other text is the reason to report.
    """
    root = Path(root)
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    records, warnings = [], []
    runs = _run_folders([p.relative_to(root) for p in files]) if not root.is_file() else {}
    for p in files:
        if p.suffix.lower() not in SUFFIXES:
            continue
        rel = p.name if root.is_file() else p.relative_to(root).as_posix()
        refused = allow(p) if allow else None
        if refused is not None:
            if refused:
                warnings.append(f"skipped {rel}: {refused}")
            continue
        try:
            found = _read_file(p, rel)
        except (ValueError, OSError, RecursionError, csv.Error) as e:
            warnings.append(f"skipped {rel}: {e}")
            continue
        found = [r for r in found if terms.norm(r.column) not in terms.COUNT_FIELDS]
        run = runs.get(Path(rel))
        if run is None:
            _add_file_facets(found, rel)
        else:
            number, series = run
            _add_file_facets(found, series)
            for r in found:
                r.series = f"{series} {r.row}"
                r.set("seed", str(number))
        records.extend(found)
    _merge_key_facets(records)
    records.extend(_repeat_stats(records))
    return records, warnings


def _run_folders(paths):
    """{path: (run number, path without that folder)} for files kept in numbered sibling folders, as in tuned/0, tuned/1,
    or in folders named by the seeds they cover, as in ensemble/0_4, ensemble/5_9.

    One numbered folder on its own is not a repeat, and numbers from 1000 up are more likely years or step counts.
    """
    series = {}
    for path in paths:
        parts = path.parts
        for i in range(len(parts) - 2, -1, -1):         # the numbered folder nearest the file
            if m := re.fullmatch(r"(\d{1,3})(?:_(\d{1,3}))?", parts[i]):
                first, last = int(m[1]), int(m[2] or m[1])
                key = (Path(*parts[:i], *parts[i + 1:]), None if m[2] is None else last - first)
                series.setdefault(key, []).append((path, first, last))
                break
    out = {}
    for (rest, width), found in series.items():
        spans = sorted({(first, last) for _, first, last in found})
        if len(spans) < 2 or width is not None and (width < 1 or any(a[1] >= b[0] for a, b in zip(spans, spans[1:]))):
            continue        # ranges must have one width and not overlap
        out.update({path: (first, rest.as_posix()) for path, first, _ in found})
    return out


def _add_file_facets(records, rel):
    parts = Path(rel).with_suffix("").parts
    names = [p for p in parts if terms.norm(p) and terms.norm(p) not in terms.GENERIC_STEMS]
    for r in records:
        for i, name in enumerate(names):
            name, metric = terms.metric_suffix(name)
            if metric and r.facets.get("metric") not in terms.METRICS:
                r.facets["metric"], r.labels["metric"] = metric, metric
            r.set(f"run{i}", name)


def _merge_key_facets(records):
    """A file name or JSON key equal to a known method/dataset value takes that field."""
    known = {}
    for r in records:
        for f, v in r.facets.items():
            if f in ("method", "dataset", "split"):
                known.setdefault(v, f)
    # one side of a grid holds one kind of thing: if some of its names are known methods, they all are
    axes = {}
    for r in records:
        for f in ("row", "col"):
            if r.facets.get(f) in known:
                axes.setdefault((r.file, f), Counter())[known[r.facets[f]]] += 1
    for r in records:
        for f in ("row", "col"):
            if f in r.facets and (r.file, f) in axes:
                target = axes[r.file, f].most_common(1)[0][0]
                value, label = r.facets.pop(f), r.labels.pop(f)
                r.facets.setdefault(target, value)
                r.labels.setdefault(target, label)
    for r in records:
        for f in [f for f in r.facets if re.fullmatch(r"(run|key)\d+", f)]:
            target = known.get(r.facets[f])
            if not target:
                continue
            value, label = r.facets.pop(f), r.labels.pop(f)
            if target not in r.facets:          # a row that names its own method or dataset wins over its folder
                r.facets[target], r.labels[target] = value, label


def _repeat_stats(records):
    """Mean and std over seeds/folds, marked as derived."""
    groups = {}
    for r in records:
        repeats = terms.REPEAT_FIELDS & r.facets.keys()
        if not repeats:
            continue
        rest = tuple(sorted((k, v) for k, v in r.facets.items() if k not in repeats))
        # across run folders the place in the file says what was measured; fields such as a duration differ per run
        groups.setdefault((r.series or r.file, r.column, () if r.series else rest), []).append(r)
    out = []
    for (file, column, _), rs in groups.items():
        if len(rs) < 2:
            continue
        values = [r.value for r in rs]
        base = {k: v for k, v in rs[0].facets.items() if k not in terms.REPEAT_FIELDS
                and all(r.facets.get(k) == v for r in rs)}
        labels = {k: v for k, v in rs[0].labels.items() if k in base}
        series, row = rs[0].series, f"{len(rs)} rows"
        if series:
            file, row = series.removesuffix(" " + rs[0].row), f"{len(rs)} runs"
        out.append(Record(statistics.fmean(values), file, row, column, dict(base), dict(labels),
                          f"mean of {len(rs)}", series))
        for kind, fn in (("sample", statistics.stdev), ("population", statistics.pstdev)):
            out.append(Record(fn(values), file, row, column, dict(base, stat="std"), dict(labels),
                              f"{kind} std of {len(rs)}"))
    return out
