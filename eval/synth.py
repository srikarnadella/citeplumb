"""Synthetic evaluation: generate results + a draft with known errors, then score the numbers check.

    python eval/synth.py [--templates dev|holdout] [--trials 300] [--seed 0]

"dev" sentences were used while building the matcher. "holdout" sentences use other
phrasings, table layouts and name styles, and were not used to change the code.
Both were written by the author of the matcher, so neither is an independent benchmark.
"""
import argparse
import random
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from citeplumb.check import check_numbers  # noqa: E402


def check(draft, results):
    section, found, _ = check_numbers(draft, results)
    return [r for _, r in found], section["not_checked"], section["warnings"]


DATASETS = ["CIFAR-10", "SVHN", "ImageNet", "MNIST", "STL-10", "PubMed"]
METHODS = ["GraphNet", "DropEdge", "MixUp", "SparseFormer", "LinProbe", "Ours"]
METRICS = {"accuracy": "accuracy", "f1": "F1", "precision": "precision", "recall": "recall"}
KINDS = ["correct", "wrong_run", "wrong_metric", "wrong_dataset", "invented"]

PROSE = {
    "dev": [
        "{m} reaches {v} {k} on {d}.",
        "On {d}, the {k} of {m} is {v}.",
        "For {d}, {m} obtains a {k} of {v}.",
        "{m} achieves {v} {k} on the {d} benchmark.",
    ],
    "holdout": [
        "Turning to {d}, we see that {m} delivers {k} = {v}.",
        "{m} (evaluated on {d}) ends up at {v} in terms of {k}.",
        "As for {k}, {d} results put {m} at {v}.",
        "The score for {m} is {v} ({k}, {d}).",
        "{d} is where {m} does well, hitting a {k} of {v}.",
        "We measured {m} on {d}. Its {k} came to {v}.",
        "Training was stable and the resulting {k} was {v} for {m}.",  # dataset never named
    ],
}


def fmt(x, style):
    return f"{x * 100:.1f}%" if style == "pct" else f"{x:.3f}"


def make_world(rng):
    methods = rng.sample(METHODS, 4)
    datasets = rng.sample(DATASETS, 3)
    metrics = rng.sample(list(METRICS), 3)
    base = {d: rng.uniform(0.55, 0.9) for d in datasets}
    # values cluster per dataset, as real tables do, so coincidences happen
    values = {(m, d, k): round(min(0.999, max(0.3, base[d] + rng.gauss(0, 0.04))), 4)
              for m in methods for d in datasets for k in metrics}
    return methods, datasets, metrics, values


def corrupt(rng, kind, key, world, style):
    methods, datasets, metrics, values = world
    m, d, k = key
    true = fmt(values[key], style)
    for _ in range(100):
        if kind == "wrong_run":
            v = fmt(values[rng.choice([x for x in methods if x != m]), d, k], style)
        elif kind == "wrong_metric":
            v = fmt(values[m, d, rng.choice([x for x in metrics if x != k])], style)
        elif kind == "wrong_dataset":
            v = fmt(values[m, rng.choice([x for x in datasets if x != d]), k], style)
        elif kind == "invented":
            v = fmt(min(0.999, values[key] + rng.choice([-1, 1]) * rng.uniform(0.002, 0.08)), style)
        else:
            return true
        if v != true:  # an "error" that prints like the truth is not an error
            return v
    return None


def write_results(path, world, layout):
    methods, datasets, metrics, values = world
    if layout == "wide":
        lines = ["method,dataset," + ",".join(metrics)]
        lines += [",".join([m, d] + [str(values[m, d, k]) for k in metrics]) for m in methods for d in datasets]
        (path / "results.csv").write_text("\n".join(lines))
    else:  # one log per method: name only in the file name
        for m in methods:
            lines = [f"dataset={d} " + " ".join(f"test_{k}={values[m, d, k]}" for k in metrics) for d in datasets]
            (path / f"{m}.log").write_text("\n".join(lines))


def pick_kind(rng):
    return "correct" if rng.random() < 0.5 else rng.choice(KINDS[1:])


def prose_trial(rng, world, templates):
    methods, datasets, metrics, _ = world
    out, truth = [], {}
    style = rng.choice(["pct", "frac"])
    for _ in range(8):
        key = (rng.choice(methods), rng.choice(datasets), rng.choice(metrics))
        kind = pick_kind(rng)
        v = corrupt(rng, kind, key, world, style)
        if v is None:
            continue
        name = "our method" if key[0] == "Ours" else key[0]
        s = rng.choice(PROSE[templates]).format(m=name, d=key[1], k=METRICS[key[2]], v=v)
        truth[len(out) * 2 + 1] = kind
        out.append(s[0].upper() + s[1:])
    return "\n\n".join(out), truth, "d.md"


def table_trial(rng, world, templates):
    methods, datasets, metrics, _ = world
    d = rng.choice(datasets)
    style = "pct" if templates == "dev" else rng.choice(["pct", "frac"])
    truth, rows = {}, []
    unit = r" (\%)" if style == "pct" else ""
    cells = {}
    for m in methods:
        row = []
        for k in metrics:
            kind = pick_kind(rng)
            v = corrupt(rng, kind, (m, d, k), world, style) or corrupt(rng, "correct", (m, d, k), world, style)
            row.append((v.rstrip("%"), kind))
        cells[m] = row
    head = " & ".join(["Method"] + [METRICS[k] + unit for k in metrics]) + r" \\"
    caption = f"Results on {d}." if templates == "dev" else f"Test performance of all models ({d})."
    lines = [r"\begin{document}", r"\begin{table}", rf"\caption{{{caption}}}", r"\begin{tabular}{lccc}", head, r"\midrule"]
    for m in methods:
        for col, (v, kind) in enumerate(cells[m]):
            truth[(len(lines) + 1, col)] = kind
        bold = r"\textbf{%s}" % m if templates == "holdout" else m
        lines.append(" & ".join([bold] + [v for v, _ in cells[m]]) + r" \\")
    lines += [r"\end{tabular}", r"\end{table}", r"\end{document}"]
    return "\n".join(lines), truth, "d.tex"


def evaluate(templates, trials, seed):
    rng = random.Random(seed)
    tally = defaultdict(Counter)
    for t in range(trials):
        world = make_world(rng)
        layout = "wide" if t % 2 == 0 else "logs"
        group, make = ("prose", prose_trial) if t % 4 < 2 else ("table", table_trial)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "res").mkdir()
            write_results(tmp / "res", world, layout)
            text, truth, name = make(rng, world, templates)
            (tmp / name).write_text(text)
            results, _, _ = check(tmp / name, tmp / "res")
        got, column = {}, Counter()
        for r in results:
            line = r.claim.line
            if group == "table":
                got[(line, column[line])] = r.verdict
                column[line] += 1
            else:
                got[line] = r.verdict
        for where, kind in truth.items():
            tally[group, kind][got.get(where, "missed (not extracted)")] += 1
    return tally


def report(tally):
    print(f"{'group':6} {'injected':14} {'n':>5} {'flagged':>8} {'ambig':>7} {'traced':>7} {'missed':>7}")
    totals = defaultdict(Counter)
    for (group, kind), c in sorted(tally.items()):
        totals["errors" if kind != "correct" else "correct"] += c
        row(group, kind, c)
    for name, c in totals.items():
        row("all", name, c)


def row(group, kind, c):
    n = sum(c.values())
    cols = [c["wrong context"] + c["not found"], c["ambiguous"], c["traced"], c["missed (not extracted)"]]
    print(f"{group:6} {kind:14} {n:5d} " + " ".join(f"{x / n:7.1%}" for x in cols))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--templates", choices=list(PROSE), default="dev")
    ap.add_argument("--trials", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    report(evaluate(a.templates, a.trials, a.seed))
