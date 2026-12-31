"""A whole paper against a whole results folder, with no names file: how much gets confirmed?

    python eval/wholepaper.py PAPER.tex RESULTS
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from citeplumb.check import check_numbers  # noqa: E402

section = check_numbers(Path(sys.argv[1]), Path(sys.argv[2]))[0]
tally = Counter(c["verdict"] for c in section["claims"])
print(f"{sum(tally.values())} numbers checked:", dict(sorted(tally.items())))
