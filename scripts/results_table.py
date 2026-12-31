"""Build the results table and the worked example, so no number in the README or site is typed by hand.

    uv run python -m scripts.results_table            # print the table
    uv run python -m scripts.results_table --write    # refresh README.md and docs/index.html

Numbers come from the saved output in eval/results/. The example is computed now, on the bundled
invented paper, by the number check (no model).
"""

import argparse
import ast
import html
import re
from collections import Counter
from pathlib import Path

from citeplumb.check import check_numbers

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "eval" / "results"
EXAMPLE = ROOT / "citeplumb" / "example"
HEADER = ["Test", "Errors flagged", "Errors let through", "Correct items flagged", "Correct items confirmed", "Run"]
PAPER_ARMS = [  # (label in eval/realpapers.py output, label here)
    ("citeplumb, tidy results.csv", "one CSV with every setting"),
    ("citeplumb, raw, main runs", "run folders, reported runs only"),
    ("citeplumb, raw run folders", "run folders, everything"),
    ("citeplumb, raw, version ticked", "run folders, reported version ticked"),
    ("search for the number", "for comparison, searching the results for the value"),
]


def read(name: str) -> str:
    return (RESULTS / f"{name}.txt").read_text()


def run_date(text: str) -> str:
    return re.search(r"run (\d{4}-\d{2}-\d{2}) UTC", text)[1]


def paper_rows() -> list[list[str]]:
    texts = [read("paper_a"), read("paper_b")]
    line = r"errors:\s*(\d+) caught\s*(\d+) passed\s*(\d+) unsettled \| correct:\s*(\d+) passed\s*(\d+) accused\s*(\d+) unsettled"
    out = []
    for arm, label in PAPER_ARMS:
        total = [0] * 6
        for text in texts:
            found = re.search(re.escape(arm) + r"\s+" + line, text)
            total = [a + int(b) for a, b in zip(total, found.groups())]
        caught, passed, unsure, confirmed, accused, open_ = total
        errors, correct = caught + passed + unsure, confirmed + accused + open_
        out.append([f"Numbers, two real papers: {label}", f"{caught} of {errors}", f"{passed} of {errors}", f"{accused} of {correct}",
                    f"{confirmed} of {correct}", run_date(texts[0])])  # fmt: skip
    return out


def synthetic_row() -> list[str]:
    text = read("synth_holdout")
    correct = re.search(r"all\s+correct\s+(\d+)\s+([\d.]+%)\s+([\d.]+%)\s+([\d.]+%)", text)
    errors = re.search(r"all\s+errors\s+(\d+)\s+([\d.]+%)\s+([\d.]+%)\s+([\d.]+%)", text)
    return ["Numbers, synthetic drafts in held-back wording", f"{errors[2]} of {errors[1]}", f"{errors[4]} of {errors[1]}",
            f"{correct[2]} of {correct[1]}", f"{correct[4]} of {correct[1]}", run_date(text)]  # fmt: skip


def citation_rows() -> list[list[str]]:
    text = read("scifact_2026-12-22")
    sections = dict(re.findall(r"^## (.+?) \(.*?\)\n(.*?)(?=^## |\Z)", text, re.M | re.S))
    out = []
    for label, names, date in [
        ("Citations: model reads the abstract", ["judged against abstracts, dev", "judged against abstracts, holdout"], "2026-12-22"),
        ("For comparison, model answering from memory", ["from memory, title only"], "2026-12-23"),
    ]:
        got = Counter()
        for name in names:
            for kind, *counts in re.findall(r"^(contradicted|no_evidence|overstated|supported)" + r"\s+(\d+)" * 5,
                                            sections[name], re.M):  # fmt: skip
                n, supported, partly, not_supported, unchecked = map(int, counts)
                side = "good" if kind == "supported" else "bad"
                got[side] += n
                got[side, "passed"] += supported
                got[side, "flagged"] += partly + not_supported
        out.append([label, f"{got['bad', 'flagged']} of {got['bad']}", f"{got['bad', 'passed']} of {got['bad']}", f"{got['good', 'flagged']} of {got['good']}",
                    f"{got['good', 'passed']} of {got['good']}", f"{date}, earlier version"])  # fmt: skip
    return out


def claude_row(model: str = "sonnet") -> list[str]:
    text = read("claude_comparison_2026-12-23")
    line = rf"claude {model}, run \d+\s+errors:\s*(\d+) caught\s*(\d+) passed\s*(\d+) unsettled \| correct:\s*(\d+) passed\s*(\d+) accused\s*(\d+) unsettled"
    total = [sum(map(int, column)) for column in zip(*re.findall(line, text))]
    caught, passed, unsure, confirmed, accused, open_ = total
    errors, correct = caught + passed + unsure, confirmed + accused + open_
    return [f"Numbers, two real papers: for comparison, Claude {model.title()} given the table and one CSV",
            f"{caught} of {errors}", f"{passed} of {errors}", f"{accused} of {correct}", f"{confirmed} of {correct}", "2026-12-23, earlier version"]  # fmt: skip


def rows() -> list[list[str]]:
    return [*citation_rows(), synthetic_row(), *paper_rows(), claude_row()]


def whole_papers() -> str:
    parts, against = [], []
    for name in ("wholepaper_a", "wholepaper_b"):
        found = re.search(r"(\d+) numbers checked: (\{.*\})", read(name))
        verdicts = ast.literal_eval(found[2])
        parts.append(f"{verdicts.get('traced', 0)} of {found[1]}")
        against.append(verdicts.get("wrong context", 0) + verdicts.get("not found", 0))
    return (f"On the two whole papers, with the raw results folders and no names file, the check marked "
            f"{parts[0]} numbers as traced on one and {parts[1]} on the other. There is no answer key for these, so "
            f"this shows coverage, not accuracy. It marked {against[0]} on the first and "
            f"{against[1]} on the second as wrong context or not found. Numbers it skips, "
            f"such as years and settings, are not in these totals.")


def leaks() -> str:
    got = Counter()
    for name in ("mutate_a", "mutate_b"):
        line = r"^\s*(nudge|swap|columns|rows)(?: swapped,)?\s+(\d+) (?:corrupted|numbers now under another name): (\{.*?\})"
        for kind, total, verdicts in re.findall(line, read(name), re.M):
            key = "value" if kind in ("nudge", "swap") else kind
            got[key] += int(total)
            got[key, "traced"] += ast.literal_eval(verdicts).get("traced", 0)
    return (f"Planted errors can still be confirmed. On the two whole papers, {got['value', 'traced']} of "
            f"{got['value']} changed values, {got['columns', 'traced']} of {got['columns']} numbers under swapped "
            f"column headings and {got['rows', 'traced']} of {got['rows']} numbers under swapped row labels still "
            f"came back as traced. Changed values were drawn only from table numbers the check had already traced, "
            f"and swapped lines whose cells could not be matched are not counted.")


def example() -> dict:
    section, _, _ = check_numbers(EXAMPLE / "paper.tex", EXAMPLE / "results")
    claim = next(c for c in section["claims"] if c["text"].startswith("85.2"))
    log = (EXAMPLE / "results" / "train.log").read_text().splitlines()[0]
    sentence = next(line for line in (EXAMPLE / "paper.tex").read_text().splitlines() if "85.2\\%" in line and line[0] != "%")
    return {"sentence": sentence.replace("\\%", "%"), "verdict": claim["verdict"], "reason": claim["reason"], "log": log}


def md_table(header: list[str], body: list[list[str]]) -> str:
    return "\n".join("| " + " | ".join(row) + " |" for row in [header, ["---"] * len(header), *body])


def html_table(header: list[str], body: list[list[str]]) -> str:
    e = html.escape
    head = "".join(f'<th scope="col">{e(h)}</th>' for h in header)
    trs = "\n".join(
        "<tr>" + "".join(f'<td data-label="{e(h)}">{e(c)}</td>' for h, c in zip(header, row)) + "</tr>" for row in body
    )
    return f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{trs}\n</tbody>\n</table>"


def build_blocks() -> dict[str, dict[str, str]]:
    body, x, e = rows(), example(), html.escape
    before, _, after = x["sentence"].partition("85.2%")
    return {
        "README.md": {
            "results": md_table(HEADER, body),
            "whole": whole_papers(),
            "leaks": leaks(),
            "example": f"```text\npaper.tex:  {x['sentence']}\ntrain.log:  {x['log']}\nverdict:    {x['verdict']}. {x['reason']}\n```",
        },
        "docs/index.html": {
            "results": html_table(HEADER, body),
            "whole": f"<p>{e(whole_papers())}</p>",
            "leaks": f"<li>{e(leaks())}</li>",
            "example": (
                f'<div class="pair">\n<div><h3>What the paper says</h3>\n<p>{e(before)}<b>85.2%</b>{e(after)}</p></div>\n'
                f'<div><h3>Verdict: {e(x["verdict"])}</h3>\n<p>{e(x["reason"])}</p></div>\n</div>\n'
                f"<p>The number is in the results, on the first line of the training log, as validation accuracy:</p>\n"
                f'<pre tabindex="0"><code>{e(x["log"])}</code></pre>'
            ),
        },
    }


def fill(text: str, blocks: dict[str, str]) -> str:
    for name, content in blocks.items():
        pattern = rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)"
        text, n = re.subn(pattern, lambda m: m[1] + content + "\n" + m[2], text, flags=re.S)
        assert n == 1, f"missing markers for {name}"
    return text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    if not ap.parse_args().write:
        print(md_table(HEADER, rows()))
        return
    for name, blocks in build_blocks().items():
        path = ROOT / name
        path.write_text(fill(path.read_text(), blocks))
        print("wrote", name)


if __name__ == "__main__":
    main()
