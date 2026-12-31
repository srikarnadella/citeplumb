"""How often is a made-up "improves by X" traced to some pair of results by coincidence?

    python eval/derived.py [--trials 500] [--app DIR]

synth.py only injects errors into plain values. Differences and relative changes are searched over many pairs, so they
are where a number can match by luck. Correct ones are generated too, to show what a stricter rule costs.
"""
import argparse
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = [  # (sentence, kind)
    ("{a} improves {k} on {d} by {v} points over {b}.", "points"),
    ("On {d}, {a} gives a {v}% relative improvement in {k} over {b}.", "relative"),
    ("On {d}, {a} raises {k} by {v} points.", "points"),                      # other side never named
    ("Our changes yield a gain of {v} points on {d}.", "points"),              # neither method nor metric named
]


def trial(rng, check_numbers):
    methods = rng.sample(["GraphNet", "DropEdge", "MixUp", "SparseFormer", "LinProbe", "BaseNet"], 5)
    datasets = rng.sample(["CIFAR-10", "SVHN", "ImageNet", "MNIST", "PubMed"], 3)
    base = {d: rng.uniform(0.6, 0.85) for d in datasets}
    value = {(m, d, k): round(base[d] + rng.gauss(0, 0.04), 4)
             for m in methods for d in datasets for k in ("accuracy", "f1")}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "res").mkdir()
        lines = ["method,dataset,accuracy,f1"]
        lines += [f"{m},{d},{value[m, d, 'accuracy']},{value[m, d, 'f1']}" for m in methods for d in datasets]
        (tmp / "res" / "results.csv").write_text("\n".join(lines))
        sentences, truth = [], {}
        for template, kind in TEMPLATES:
            for wanted in ("correct", "made up"):
                a, b = rng.sample(methods, 2)
                d, k = rng.choice(datasets), rng.choice(["accuracy", "f1"])
                hi, lo = sorted((value[a, d, k], value[b, d, k]), reverse=True)
                a, b = (a, b) if value[a, d, k] >= value[b, d, k] else (b, a)
                real = (hi - lo) * 100 if kind == "points" else (hi - lo) / lo * 100
                if real < 0.2:
                    continue
                shown = real if wanted == "correct" else rng.uniform(0.5, 9.0)
                if wanted == "made up" and f"{shown:.1f}" == f"{real:.1f}":
                    continue
                truth[len(sentences) * 2 + 1] = (template, wanted)
                sentences.append(template.format(a=a, b=b, d=d, k={"f1": "F1"}.get(k, k), v=f"{shown:.1f}"))
        (tmp / "d.md").write_text("\n\n".join(sentences))
        section, _, _ = check_numbers(tmp / "d.md", tmp / "res")
    got = {c["line"]: c["verdict"] for c in section["claims"]}
    return [(*truth[line], got.get(line, "not extracted")) for line in truth]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--trials", type=int, default=500)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--app", default=str(HERE.parent))
    args = p.parse_args()
    sys.path.insert(0, args.app)
    from citeplumb.check import check_numbers
    rng = random.Random(args.seed)
    tally = Counter(row for _ in range(args.trials) for row in trial(rng, check_numbers))
    print(f"{'number':9}{'n':>6}{'traced':>9}{'ambig':>8}{'flagged':>9}  sentence")
    for template, _ in TEMPLATES:
        for wanted in ("correct", "made up"):
            c = {v: n for (t, w, v), n in tally.items() if (t, w) == (template, wanted)}
            n = sum(c.values())
            flagged = c.get("wrong context", 0) + c.get("not found", 0)
            print(f"{wanted:9}{n:6}{c.get('traced', 0) / n:9.1%}{c.get('ambiguous', 0) / n:8.1%}{flagged / n:9.1%}  {template}")


if __name__ == "__main__":
    main()
