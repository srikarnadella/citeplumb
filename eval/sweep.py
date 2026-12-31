"""Made-up values against results that offer many chances to match: how many come back "traced"?

    python eval/sweep.py [--app DIR]

Two shapes of real results folders: one run logged every epoch, and many run folders with names the paper never uses.
The last value of the run (or of one folder) is reported too, to show what a stricter rule costs.
"""
import argparse
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def epochs(rng, folder):
    value, lines = 0.55, []
    for e in range(1, 91):
        value = min(0.93, value + rng.uniform(-0.004, 0.012))
        lines.append(f"epoch={e} method=ours dataset=CIFAR-10 test_accuracy={value:.4f}")
    (folder / "train.log").write_text("\n".join(lines))
    return value


def folders(rng, folder):
    for i in range(12):
        (folder / f"exp_{i:03}").mkdir()
        value = rng.uniform(0.7, 0.9)
        (folder / f"exp_{i:03}" / "eval.csv").write_text(f"dataset,accuracy\nCIFAR-10,{value:.4f}\n")
    return value


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--app", default=str(HERE.parent))
    p.add_argument("--trials", type=int, default=40)
    args = p.parse_args()
    sys.path.insert(0, args.app)
    from citeplumb.check import check_numbers

    for name, make in (("90 epochs, one run", epochs), ("12 unnamed run folders", folders)):
        rng, tally = random.Random(0), {"reported": Counter(), "made up": Counter()}
        for _ in range(args.trials):
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                (tmp / "res").mkdir()
                real = make(rng, tmp / "res")
                shown = [("reported", f"{real * 100:.1f}")]
                shown += [("made up", f"{rng.uniform(70, 90):.1f}") for _ in range(10)]
                (tmp / "d.md").write_text("\n\n".join(
                    f"Our method reaches {v}% accuracy on CIFAR-10." for _, v in shown))
                section, _, _ = check_numbers(tmp / "d.md", tmp / "res")
            for claim in section["claims"]:
                tally[shown[(claim["line"] - 1) // 2][0]][claim["verdict"]] += 1
        print(name)
        for kind, c in tally.items():
            n = sum(c.values())
            print(f"  {kind:9}{n:5}  traced {c['traced'] / n:6.1%}  ambiguous {c['ambiguous'] / n:6.1%}"
                  f"  flagged {(c['wrong context'] + c['not found']) / n:6.1%}")


if __name__ == "__main__":
    main()
