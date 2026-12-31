"""False confirmations on a real paper, with no answer key: corrupt numbers the tool confirms and see if it still does.

    python eval/mutate.py PAPER.tex RESULTS [--rounds 3]

Each round changes at most one number per table row, so the rest of the row is as the authors wrote it:
"nudge" moves the last digit, "swap" puts in a different number from the same paragraph or table.
A corrupted number that still comes back traced is a false confirmation (or, rarely, happens to be true).
"""
import argparse
import random
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from citeplumb.check import check_numbers      # noqa: E402


def nudge(text, rng):
    digits = [i for i, c in enumerate(text) if c.isdigit()]
    i = digits[-1]
    return text[:i] + str((int(text[i]) + rng.choice((2, 3, 4, 6, 7, 8))) % 10) + text[i + 1:]


CELLS = re.compile(r"(?<!\\)&")


def number(cell):
    found = re.findall(r"^\W*(\d*\.?\d+)(?![a-zA-Z])", re.sub(r"\\[a-zA-Z]+(\[[^\]]*\])?\{?", "", cell.strip()))
    return float(found[0]) if found else None


def relabel(source, cells, kind, rng):
    """Swap two column headers, or two row labels, of one table: every number stays, under another name.
    Returns (lines, {line: columns whose number now sits under a name it did not have}, the two names) or None."""
    split = CELLS.split
    numbered = sorted({c["line"] for c in cells})
    if kind == "rows":
        a, b = rng.sample(numbered, 2)
        x, y = split(source[a - 1]), split(source[b - 1])
        if x[0].strip() == y[0].strip() or len(x) != len(y):
            return None
        lines = list(source)
        lines[a - 1], lines[b - 1] = "&".join([y[0]] + x[1:]), "&".join([x[0]] + y[1:])
        differ = {k for k in range(1, len(x)) if number(x[k]) != number(y[k])}
        return lines, {a: differ, b: differ}, (x[0].strip(), y[0].strip())
    n = next((i for i in range(numbered[0] - 1, 0, -1)
              if "&" in source[i - 1] and not any(number(p) is not None for p in split(source[i - 1])[1:])), None)
    if n is None:
        return None
    head = split(source[n - 1])
    end = re.search(r"\s*\\\\.*$", head[-1])
    tail, head[-1] = (end[0], head[-1][:end.start()]) if end else ("", head[-1])
    if len(head) < 3:
        return None
    i, j = rng.sample(range(1, len(head)), 2)
    lines = list(source)
    names = head[i].strip(), head[j].strip()
    head[i], head[j] = head[j], head[i]
    lines[n - 1] = "&".join(head) + tail
    moved = {}
    for line in numbered:
        parts = split(source[line - 1])
        if max(i, j) < len(parts) and number(parts[i]) != number(parts[j]):
            moved[line] = {i, j}
    return lines, moved, names


def swaps(paper, results, rounds, seed=0):
    """One table of each caption swapped at a time, all in one check, across the paper and its included files."""
    rng = random.Random(seed)
    base = check_numbers(paper, results, flat=False)[0]["claims"]
    tables, sources, work = confirmed_tables(paper, base)
    tally, leaks, uncounted = Counter(), [], 0
    for r in range(rounds):
        for kind in ("columns", "rows"):
            edited, wanted, done = dict(sources), [], set()
            for (name, _), cells in tables.items():
                if len({c["line"] for c in cells}) < 2:
                    continue
                made = relabel(edited[name], cells, kind, rng)
                if not made:
                    continue
                lines, moved, names = made
                if done & {(name, n) for n in moved}:
                    continue
                edited[name] = lines
                done |= {(name, n) for n in moved}
                wanted += [(name, n, columns, names) for n, columns in moved.items()]
            write(work, edited)
            got = check_numbers(work / Path(paper).name, results)[0]["claims"]
            for name, n, columns, names in wanted:
                on_line = [c for c in got if c["line"] == n and c["kind"] == "table" and Path(c["file"]).name == Path(name).name]
                places = [k for k, p in enumerate(CELLS.split(edited[name][n - 1])) if k and number(p) is not None]
                if len(places) != len(on_line):       # which claim is which column is not certain
                    uncounted += 1
                    continue
                for k, c in zip(places, on_line):
                    if k in columns:
                        tally[kind, c["verdict"]] += 1
                        if c["verdict"] == "traced":
                            leaks.append((kind, *names, c["line"], c["text"], c["reason"]))
    shutil.rmtree(work.parent)
    if uncounted:
        print(f"  ({uncounted} swapped lines not counted: their cells could not be matched to claims)")
    return tally, leaks


def confirmed_tables(paper, claims):
    """{(file, caption): confirmed table claims}, the lines of each such file, and a scratch copy of the paper."""
    root = Path(paper).resolve().parent
    found = {p.name: p for p in sorted(root.rglob("*")) if p.suffix.lower() in (".tex", ".md", ".latex", ".ltx")}
    tables, sources = {}, {}
    for c in claims:
        if c["verdict"] == "traced" and c["kind"] == "table":
            path = found[Path(c["file"]).name]
            name = path.relative_to(root).as_posix()
            sources.setdefault(name, path.read_text(encoding="utf-8", errors="replace").split("\n"))
            tables.setdefault((name, c["caption"]), []).append(c)
    work = Path(tempfile.mkdtemp()) / "paper"
    shutil.copytree(root, work)
    return tables, sources, work


def write(work, files):
    for name, lines in files.items():
        (work / name).write_text("\n".join(lines), encoding="utf-8")


def run(paper, results, rounds, seed=0):
    rng = random.Random(seed)
    base = check_numbers(paper, results)[0]["claims"]
    tables, sources, work = confirmed_tables(paper, base)
    by_line = {}
    for (name, caption), cells in tables.items():
        for c in cells:
            by_line.setdefault((name, c["line"]), []).append(c)
    tally, leaks = Counter(), []
    for r in range(rounds):
        kind = ("nudge", "swap")[r % 2]
        edited, planted = {name: list(lines) for name, lines in sources.items()}, []
        for (name, n), cells in by_line.items():
            c = rng.choice(cells)
            line, old = edited[name][n - 1], c["text"]
            others = [t["text"] for t in tables[name, c["caption"]] if t["text"].rstrip("%") != old.rstrip("%")]
            if kind == "swap" and not others:
                continue
            new = nudge(old, rng) if kind == "nudge" else rng.choice(others)
            written = old.replace("%", "\\%") if old.replace("%", "\\%") in line else old
            if line.count(written) != 1 or new == old:
                continue
            edited[name][n - 1] = line.replace(written, new.replace("%", "\\%") if "\\%" in written else new)
            planted.append((name, n, new))
        write(work, edited)
        got = check_numbers(work / Path(paper).name, results)[0]["claims"]
        for name, n, new in planted:
            same = [c for c in got if c["line"] == n and Path(c["file"]).name == Path(name).name and c["text"] == new]
            if not same:
                continue
            verdict = "traced" if all(c["verdict"] == "traced" for c in same) else \
                next(c["verdict"] for c in same if c["verdict"] != "traced")
            tally[kind, verdict] += 1
            if verdict == "traced":
                leaks.append((kind, n, new, same[0]["cell"], same[0]["reason"]))
    shutil.rmtree(work.parent)
    return sum(map(len, tables.values())), tally, leaks


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paper", type=Path)
    p.add_argument("results", type=Path)
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--show", type=int, default=6)
    args = p.parse_args()
    confirmed, tally, leaks = run(args.paper, args.results, args.rounds)
    print(f"{confirmed} table numbers confirmed as written")
    for kind in ("nudge", "swap"):
        total = sum(n for (k, _), n in tally.items() if k == kind)
        print(f"  {kind:5} {total:4} corrupted:", {v: n for (k, v), n in tally.items() if k == kind})
    for leak in leaks[:args.show]:
        print("  still traced:", *leak)
    tally, leaks = swaps(args.paper, args.results, args.rounds)
    for kind in ("columns", "rows"):
        total = sum(n for (k, _), n in tally.items() if k == kind)
        print(f"  {kind} swapped, {total:4} numbers now under another name:", {v: n for (k, v), n in tally.items() if k == kind})
    for leak in leaks[:args.show]:
        print("  still traced:", *leak)


if __name__ == "__main__":
    main()
