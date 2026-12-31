"""Difference sentences in wordings the matcher was not written against: correct and made-up, one paragraph each.

    python eval/phrasings.py [--app DIR]

A correct number that comes back flagged is the worst outcome: it accuses the author.
"""
import argparse
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
# sentence, and how the true value is computed from (better, worse) accuracy or (lower, higher) latency
CASES = [
    ("{b} trails {a} by {v} points in accuracy on {d}.", "points"),
    ("Compared with {b}, {a} is {v} points higher in accuracy on {d}.", "points"),
    ("On {d}, {a} outperforms {b} by {v} points in accuracy.", "points"),
    ("{a} shows a {v}-point accuracy gain over {b} on {d}.", "points"),
    ("The accuracy gap between {a} and {b} on {d} is {v} points.", "points"),
    ("{a} cuts latency by {v}% relative to {b} on {d}.", "cut"),
    ("On {d}, {a} is {v}% faster than {b} in latency.", "cut"),
    ("{a} improves accuracy over {b} by {v} points on {d} and by {w} points on {e}.", "two"),
]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--app", default=str(HERE.parent))
    p.add_argument("--trials", type=int, default=100)
    args = p.parse_args()
    sys.path.insert(0, args.app)
    from citeplumb.check import check_numbers

    rng, tally = random.Random(5), {}
    for _ in range(args.trials):
        methods = rng.sample(["GraphNet", "DropEdge", "MixUp", "SparseFormer", "LinProbe"], 4)
        datasets = rng.sample(["CIFAR-10", "SVHN", "ImageNet", "PubMed"], 2)
        acc = {(m, d): round(rng.uniform(0.6, 0.9), 4) for m in methods for d in datasets}
        lat = {(m, d): round(rng.uniform(8, 40), 1) for m in methods for d in datasets}
        for template, kind in CASES:
            for wanted in ("correct", "made up"):
                d, e = datasets
                a, b = rng.sample(methods, 2)
                table = lat if kind == "cut" else acc
                if (table[a, d] < table[b, d]) != (kind == "cut"):
                    a, b = b, a
                if kind == "two" and acc[a, e] <= acc[b, e]:
                    continue
                if kind == "cut":
                    real = [(lat[b, d] - lat[a, d]) / lat[b, d] * 100]
                else:
                    real = [(acc[a, x] - acc[b, x]) * 100 for x in ((d, e) if kind == "two" else (d,))]
                if min(real) < 1:
                    continue
                shown = [f"{x if wanted == 'correct' else x + rng.choice([-1, 1]) * rng.uniform(0.4, 3):.1f}" for x in real]
                text = template.format(a=a, b=b, d=d, e=e, v=shown[0], w=shown[-1])
                with tempfile.TemporaryDirectory() as tmp:
                    tmp = Path(tmp)
                    (tmp / "res").mkdir()
                    rows = [f"{m},{x},{acc[m, x]},{lat[m, x]}" for m in methods for x in datasets]
                    (tmp / "res" / "results.csv").write_text("\n".join(["method,dataset,accuracy,latency_ms"] + rows))
                    (tmp / "d.md").write_text(text)
                    section, _, _ = check_numbers(tmp / "d.md", tmp / "res")
                got = {c["text"].rstrip("%"): c["verdict"] for c in section["claims"]}
                for v in shown:
                    tally.setdefault((template, wanted), Counter())[got.get(v, "not extracted")] += 1
    print(f"{'number':8}{'n':>4}{'traced':>8}{'ambig':>7}{'flagged':>8}{'unread':>7}  sentence")
    for (template, wanted), c in tally.items():
        n = sum(c.values())
        print(f"{wanted:8}{n:4}{c['traced'] / n:8.0%}{c['ambiguous'] / n:7.0%}"
              f"{(c['wrong context'] + c['not found']) / n:8.0%}{c['not extracted'] / n:7.0%}  {template}")


if __name__ == "__main__":
    main()
