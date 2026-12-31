"""Real papers, real result files, planted errors: citeplumb against searching for the number and asking Claude.

    python eval/realpapers.py a --repo rtdl-revisiting-models --tex data/table_neural_networks.tex --work DIR
    python eval/realpapers.py b --repo rtdl-num-embeddings --tex data/table_dl_gbdt.tex --work DIR [--claude]

Get the code with `git clone` (github.com/yandex-research/<repo>) and the paper source from arxiv.org/e-print/<id>
(a: 2106.11959, b: 2203.05556). Nothing of theirs is stored here.

The answer key is worked out below from the raw files, without citeplumb: a cell is used only if the mean over its
seeds rounds to the printed value. About half the cells then get an error. Errors are planted, not the authors'.
Every arm gets the same table; "claude" and "search" get the tidy results.csv, citeplumb gets it too, and is also
run on the raw result folders.
"""
import argparse
import csv
import json
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAPERS = {
    "a": dict(
        datasets={"CA": "california_housing", "AD": "adult", "HE": "helena", "JA": "jannis", "HI": "higgs_small",
                  "AL": "aloi", "EP": "epsilon", "YE": "year", "CO": "covtype", "YA": "yahoo", "MI": "microsoft"},
        methods={"TabNet": "tabnet", "SNN": "snn", "AutoInt": "autoint", "GrowNet": "grownet", "MLP": "mlp",
                 "DCN2": "dcn2", "NODE": "node", "ResNet": "resnet", "FT-T": "ft_transformer"},
        runs=lambda repo, m, d, config: sorted((repo / "output" / d / m / config).glob("*/stats.json")),
        configs=("tuned", "default"),
        caption=r"Test scores of deep models, each averaged over 15 seeds. FT-T means FT-Transformer; "
                r"\textdownarrow\ marks RMSE and \textuparrow\ marks accuracy. Test set."),
    "b": dict(
        datasets={"GE": "gesture", "CH": "churn", "CA": "california", "HO": "house", "AD": "adult", "OT": "otto",
                  "HI": "higgs-small", "FB": "fb-comments", "SA": "santander", "CO": "covtype", "MI": "microsoft"},
        methods={name: name.lower() for name in
                 ("MLP", "MLP-LR", "MLP-Q-LR", "MLP-T-LR", "MLP-PLR", "ResNet", "ResNet-LR", "ResNet-Q-LR",
                  "ResNet-T-LR", "ResNet-PLR", "Transformer-L", "Transformer-LR", "Transformer-Q-LR",
                  "Transformer-T-LR", "Transformer-PLR")} | {"CatBoost": "catboost_", "XGBoost": "xgboost_"},
        runs=lambda repo, m, d, config: sorted((repo / "exp" / m / d / config).glob("*/report.json")),
        configs=("0_ensemble_5", "0_evaluation"),     # this table reports ensembles
        caption=r"Test scores of ensembles: boosted trees, baseline deep models and variants with numerical embeddings. "
                r"\textdownarrow\ marks RMSE and \textuparrow\ marks accuracy. Test set."),
}


def read_results(paper, repo):
    """{(method, config, dataset, split): [metric name, value per seed]}"""
    out = {}
    for method in paper["methods"].values():
        for dataset in paper["datasets"].values():
            for config in paper["configs"]:
                for path in paper["runs"](repo, method, dataset, config):
                    metrics = json.loads(path.read_text())["metrics"]
                    for split in ("val", "test"):
                        name = "rmse" if "rmse" in metrics[split] else "accuracy"
                        out.setdefault((method, config, dataset, split), [name, []])[1].append(metrics[split][name])
    return out


def cells(tex, paper):
    """(row name, column name, printed text) for every number in a results column, and the table's lines."""
    lines = tex.split("\n")
    header = next(l for l in lines if l.startswith("{} &"))
    columns = [c.split()[0] for c in header.split("\\\\")[0].split("&")[1:] if c.split()]
    found = []
    for n, line in enumerate(lines):
        parts = line.split("&")
        row = parts[0].strip()
        if row not in paper["methods"]:
            continue
        for i, part in enumerate(parts[1:], 1):
            m = re.search(r"\d+\.\d+", part)
            if m and i <= len(columns) and columns[i - 1] in paper["datasets"]:
                found.append((n, i, row, columns[i - 1], m[0]))
    return found, lines


def show(value, like):
    return f"{value:.{len(like.split('.')[1])}f}"


def plant(paper, results, found, seed):
    """Label each reproducible cell; returns (kept cells with what to print and why, number not reproduced)."""
    rng = random.Random(seed)
    main, other = paper["configs"]

    def mean(m, c, d, s):
        hit = results.get((m, c, d, s))
        return (hit[0], statistics.fmean(hit[1])) if hit else None

    good, lost = [], 0
    for n, i, row, column, printed in found:
        m, d = paper["methods"][row], paper["datasets"][column]
        truth = mean(m, main, d, "test")
        if truth and show(truth[1], printed) == printed:
            good.append((n, i, row, column, printed, m, d, truth[0]))
        else:
            lost += 1
    rng.shuffle(good)
    kinds = ["wrong method", "wrong dataset", "other config", "val not test", "one seed", "invented"]
    out = []
    for k, (n, i, row, column, printed, m, d, metric) in enumerate(good):
        kind, value = "correct", printed
        if k % 2:
            for kind in rng.sample(kinds, len(kinds)):
                if kind == "wrong method":
                    pool = [mean(x, main, d, "test") for x in paper["methods"].values() if x != m]
                elif kind == "wrong dataset":
                    pool = [mean(m, main, x, "test") for x in paper["datasets"].values() if x != d]
                    pool = [p for p in pool if p and p[0] == metric]
                elif kind == "other config":
                    pool = [mean(m, other, d, "test")]
                elif kind == "val not test":
                    pool = [mean(m, main, d, "val")]
                elif kind == "one seed":
                    pool = [(metric, v) for v in results[m, main, d, "test"][1]]
                else:
                    step = 10 ** -len(printed.split(".")[1])
                    pool = [(metric, float(printed) + rng.choice([-1, 1]) * rng.randint(3, 30) * step)]
                options = sorted({show(p[1], printed) for p in pool if p} - {printed})
                if options:
                    value = rng.choice(options)
                    break
            else:
                kind = "correct"
        out.append(dict(line=n, cell=i, row=row, column=column, shown=value, truth=printed, kind=kind))
    return sorted(out, key=lambda c: (c["line"], c["cell"])), lost


def draft(lines, planted, caption):
    lines = list(lines)
    for c in planted:
        parts = lines[c["line"]].split("&")
        parts[c["cell"]] = parts[c["cell"]].replace(c["truth"], c["shown"])
        lines[c["line"]] = "&".join(parts)
    body = "\n".join(lines)
    return f"\\begin{{document}}\n\\begin{{table}}\n\\caption{{{caption}}}\n{body}\n\\end{{table}}\n\\end{{document}}\n"


def tidy(results, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["method", "config", "dataset", "split", "accuracy", "rmse", "seeds"])
        for (m, c, d, s), (metric, values) in sorted(results.items()):
            v = f"{statistics.fmean(values):.6f}"
            w.writerow([m, c, d, s, v if metric == "accuracy" else "", v if metric == "rmse" else "", len(values)])


# ---- the arms: each returns {(row, column): "ok" | "wrong" | "unsure" | "unread"}

def search(planted, results):
    values = [statistics.fmean(v) for _, v in results.values()]
    return {(c["row"], c["column"]): "ok" if any(show(v, c["shown"]) == c["shown"] for v in values) else "wrong"
            for c in planted}


def citeplumb(planted, tex_file, results_path, aliases, runs=()):
    from citeplumb.check import check_numbers
    section, _, _ = check_numbers(tex_file, results_path, alias_file=aliases, runs=runs)
    rows = {}
    for n, line in enumerate(tex_file.read_text().split("\n"), 1):
        rows[n] = line.split("&")[0].strip()
    got = {}
    by_line = {}
    for claim in section["claims"]:
        by_line.setdefault(claim["line"], []).append(claim)
    for c in planted:
        verdict = "unread"
        for claim in by_line.get(c["line"] + 4, []):       # four lines of preamble in draft()
            column = claim["cell"].split(" | ")[-1].split()
            if column and column[0] == c["column"] and rows.get(claim["line"]) == c["row"]:
                verdict = {"traced": "ok", "ambiguous": "unsure"}.get(claim["verdict"], "wrong")
        got[c["row"], c["column"]] = verdict
    return got


def claude(planted, tex, csv_text, notation, model, binary="claude"):
    prompt = f"""Check every number in this results table against the results file. The table reports TEST metrics of the
tuned models ("{notation['config']}"), averaged over seeds; the file has one row per method, config, dataset and split.
Names in the table stand for these names in the file: {json.dumps(notation['names'])}

<table>
{tex}
</table>

<results.csv>
{csv_text}
</results.csv>

A number is "wrong" if it is not the value of its own method and dataset in the test split of that config, rounded as
written. Reply with only a JSON array, one object for every number in the table:
{{"row": "<row name>", "column": "<column name>", "verdict": "ok" | "wrong" | "unsure"}}"""
    with tempfile.TemporaryDirectory() as empty:
        run = subprocess.run([binary, "-p", "--model", model, "--output-format", "json", "--tools", "",
                              "--strict-mcp-config", "--disable-slash-commands", "--safe-mode",
                              "--no-session-persistence"], input=prompt, capture_output=True, text=True, cwd=empty,
                             timeout=900)
    envelope = json.loads(run.stdout)
    reply = envelope.get("result", "")
    try:
        items = json.loads(reply[reply.find("["):reply.rfind("]") + 1])
    except ValueError:
        items = []
    said = {(str(i.get("row")), str(i.get("column")).split()[0]): i.get("verdict") for i in items if isinstance(i, dict)
            and str(i.get("column")).split()}
    return ({(c["row"], c["column"]): said.get((c["row"], c["column"]), "unread") for c in planted},
            envelope.get("total_cost_usd") or 0.0)


def score(name, planted, got, seconds, cost=0.0):
    bad = [got[c["row"], c["column"]] for c in planted if c["kind"] != "correct"]
    good = [got[c["row"], c["column"]] for c in planted if c["kind"] == "correct"]
    b, g = Counter(bad), Counter(good)
    print(f"{name:28} errors: {b['wrong']:3} caught {b['ok']:3} passed {b['unsure'] + b['unread']:3} unsettled | "
          f"correct: {g['ok']:3} passed {g['wrong']:3} accused {g['unsure'] + g['unread']:3} unsettled | "
          f"{seconds:6.1f}s ${cost:.3f}")
    missed = Counter(c["kind"] for c in planted if c["kind"] != "correct" and got[c["row"], c["column"]] == "ok")
    if missed:
        print(f"{'':28} passed errors by kind: {dict(missed)}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paper", choices=PAPERS)
    p.add_argument("--repo", required=True, type=Path, help="clone of the paper's code repository")
    p.add_argument("--tex", required=True, type=Path, help="the results table from the paper source")
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--app", default=str(HERE.parent))
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--claude", action="store_true", help="also run the Claude arm (3 haiku calls, 1 sonnet call)")
    args = p.parse_args()
    sys.path.insert(0, args.app)
    paper = PAPERS[args.paper]

    results = read_results(paper, args.repo)
    found, lines = cells(args.tex.read_text(), paper)
    planted, lost = plant(paper, results, found, args.seed)
    args.work.mkdir(parents=True, exist_ok=True)
    tex_file, table_csv, aliases = args.work / "draft.tex", args.work / "results.csv", args.work / "aliases.json"
    tex_file.write_text(draft(lines, planted, paper["caption"]))
    tidy(results, table_csv)
    names = {**paper["methods"], **paper["datasets"]}
    aliases.write_text(json.dumps({v: [k] for k, v in names.items() if k.lower() != v.lower()}))
    (args.work / "key.json").write_text(json.dumps(planted, indent=1))
    kinds = Counter(c["kind"] for c in planted)
    print(f"{len(found)} numbers in the table, {len(planted)} reproduced from the raw files ({lost} not, left out)")
    print(f"planted: {dict(kinds)}")

    start = time.time()
    score("search for the number", planted, search(planted, results), time.time() - start)
    raw = args.repo / ("output" if args.paper == "a" else "exp")
    main_only = args.work / "main-runs"         # the raw folders, keeping only the config the table reports
    for path in raw.glob(f"*/*/{paper['configs'][0]}/*/*.json"):
        target = main_only / path.relative_to(raw)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    # the last row is what a new user can do: all the raw folders, ticking the one version the table reports
    for label, where, runs in (("citeplumb, tidy results.csv", table_csv, ()), ("citeplumb, raw run folders", raw, ()),
                               ("citeplumb, raw, main runs", main_only, ()),
                               ("citeplumb, raw, version ticked", raw, paper["configs"][:1])):
        start = time.time()
        got = citeplumb(planted, tex_file, where, aliases, runs)
        score(label, planted, got, time.time() - start)
        (args.work / f"got-{re.sub(r'[^a-z]+', '-', label.lower())}.json").write_text(json.dumps([[*k, v] for k, v in got.items()]))
    if args.claude:
        notation = {"config": paper["configs"][0], "names": names}
        for model, times in (("haiku", 3), ("sonnet", 1)):
            for i in range(times):
                start = time.time()
                got, cost = claude(planted, tex_file.read_text(), table_csv.read_text(), notation, model)
                score(f"claude {model}, run {i + 1}", planted, got, time.time() - start, cost)


if __name__ == "__main__":
    main()
