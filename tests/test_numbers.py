import json
from pathlib import Path

import pytest

from citeplumb.check import check_numbers
from citeplumb.cli import main
from citeplumb.nums.extract import extract
from citeplumb.nums.numbers import find_numbers

DEMO = Path(__file__).parent.parent / "citeplumb" / "example"


def check(draft, results):
    section, found, _ = check_numbers(draft, results)
    return [r for _, r in found], section["not_checked"], section["warnings"]
CSV = """method,dataset,accuracy,f1
baseline,CIFAR-10,0.7912,0.7744
ours,CIFAR-10,0.8423,0.8301
ours,SVHN,0.9137,0.9012
"""


def run(tmp_path, draft, files=None, name="d.md"):
    res = tmp_path / "results"
    res.mkdir(exist_ok=True)
    for fname, body in (files or {"eval.csv": CSV}).items():
        (res / fname).write_text(body)
    (tmp_path / name).write_text(draft)
    return check(tmp_path / name, res)[0]


def verdicts(tmp_path, draft, **kw):
    return [r.verdict for r in run(tmp_path, draft, **kw)]


def test_number_parsing():
    nums = find_numbers("1,234 and 84.20% and -3e-2, GPT 3D v1.2.3")
    assert [(n.value, n.decimals, n.percent) for n in nums] == [(1234, 0, False), (84.2, 2, True), (-0.03, 2, False)]


@pytest.mark.parametrize("text,expected", [
    ("Our method reaches 84.2% accuracy on CIFAR-10.", "traced"),
    ("Our method reaches an accuracy of 0.84 on CIFAR-10.", "traced"),
    ("Our method reaches 84.3% accuracy on CIFAR-10.", "not found"),
    ("Our method reaches 79.1% accuracy on CIFAR-10.", "wrong context"),
    ("Our method reaches 83.0% accuracy on CIFAR-10.", "wrong context"),
    ("Our method reaches 91.4% accuracy on CIFAR-10.", "wrong context"),
    ("We observed 84.2% in one case.", "ambiguous"),
    ("The accuracy gap is 5.1 points between ours and baseline on CIFAR-10.", "traced"),
    ("Our method improves accuracy by 6.5% relative on CIFAR-10 over baseline.", "traced"),
])
def test_verdicts(tmp_path, text, expected):
    assert verdicts(tmp_path, text) == [expected]


def test_two_numbers_one_sentence(tmp_path):
    ok = "The baseline gets 79.1% accuracy, whereas ours gets 84.2% accuracy on CIFAR-10."
    assert verdicts(tmp_path, ok) == ["traced", "traced"]
    swapped = "The baseline gets 84.2% accuracy, whereas ours gets 79.1% accuracy on CIFAR-10."
    assert verdicts(tmp_path, swapped) == ["wrong context", "wrong context"]


def test_markdown_table(tmp_path):
    md = "Results on CIFAR-10.\n\n| Method | Accuracy (%) | F1 |\n|---|---|---|\n| baseline | 79.1 | 0.774 |\n| ours | 77.4 | 0.830 |\n"
    assert verdicts(tmp_path, md) == ["traced", "traced", "wrong context", "traced"]


def test_skips_non_results():
    claims, _ = extract("In 2024, Section 3.2 [12] used ResNet-50 with 5 seeds and a learning rate of 0.001.", False)
    assert claims == []


def test_latex_lines_and_comments():
    claims, _ = extract("\\begin{document}\n% 99.9\nAccuracy was 84.2\\%.\n\\end{document}\n", True)
    assert [(c.num.value, c.line) for c in claims] == [(84.2, 3)]


def test_seed_mean_and_std(tmp_path):
    body = "method,seed,accuracy\nours,0,0.80\nours,1,0.82\nours,2,0.84\n"
    got = run(tmp_path, "Ours reaches 82.0 ± 2.0% accuracy.", files={"r.csv": body})
    assert [r.verdict for r in got] == ["traced", "traced"]
    assert got[0].derived == "mean of 3"


def test_json_jsonl_log(tmp_path):
    files = {
        "a.json": json.dumps({"ours": {"accuracy": 0.9}, "baseline": {"accuracy": 0.7}}),
        "b.jsonl": '{"method": "other", "loss": 0.25}\n',
        "c.log": "method=third latency=1,234\n",
    }
    text = ("Ours has accuracy 0.90. Baseline has accuracy 0.90. The other loss is 0.25. "
            "The third latency is 1,234 ms.")
    assert verdicts(tmp_path, text, files=files) == ["traced", "wrong context", "traced", "traced"]


def test_bad_result_file_is_skipped(tmp_path):
    (tmp_path / "bad.json").write_text("{")
    (tmp_path / "d.md").write_text("Accuracy 0.5")
    _, _, warnings = check(tmp_path / "d.md", tmp_path)
    assert warnings and "bad.json" in warnings[0]


def test_html_is_escaped(tmp_path):
    files = {"r.csv": "method,accuracy\n<script>x</script>,0.9\n"}
    run(tmp_path, "<img src=x onerror=1> reaches accuracy 0.9.", files=files)
    main([str(tmp_path / "d.md"), "--results", str(tmp_path / "results"), "--out", str(tmp_path / "o")])
    page = (tmp_path / "o" / "report.html").read_text()
    assert "<script" not in page and "<img" not in page


def test_demo_catches_planted_errors(capsys, tmp_path):
    code = main([str(DEMO / "paper.tex"), "--results", str(DEMO / "results"), "--only", "numbers", "--out", str(tmp_path)])
    assert code == 1
    claims = json.loads((tmp_path / "report.json").read_text())["numbers"]["claims"]
    flagged = {(c["line"], c["text"]) for c in claims if c["verdict"] in ("wrong context", "not found")}
    assert flagged == {(16, "85.2%"), (18, "0.830"), (20, "0.812"), (32, "88.1")}
    assert all(c["verdict"] == "traced" for c in claims if (c["line"], c["text"]) not in flagged)


def test_table_row_line_numbers_skip_rules():
    tex = "\\begin{tabular}{ll}\nMethod & Acc \\\\\n\\midrule\nours & 0.84 \\\\\n\\end{tabular}\n"
    claims, _ = extract(tex, True)
    assert [c.line for c in claims] == [4]


def test_unnamed_method_is_ambiguous(tmp_path):
    body = "method,dataset,accuracy\nours,CIFAR-10,0.84\nbaseline,CIFAR-10,0.79\n"
    got = verdicts(tmp_path, "Accuracy on CIFAR-10 was 79.0%.", files={"r.csv": body})
    assert got == ["ambiguous"]


@pytest.mark.parametrize("text", [
    "The baseline and ours reach 79.1% and 84.2% accuracy on CIFAR-10, respectively.",
    "Ours reaches 84.2 and 91.4 accuracy on CIFAR-10 and SVHN.",
])
def test_lists_are_not_flagged(tmp_path, text):
    assert set(verdicts(tmp_path, text)) <= {"traced", "ambiguous"}


@pytest.mark.parametrize("text,expected", [
    ("Ours raises accuracy by 0.7 points over baseline.", "traced"),
    ("Ours raises accuracy by 0.7 pp over baseline.", "traced"),
    ("Ours raises accuracy by 0.0 points over baseline.", "not found"),    # 0.007 is not 0.0 points
])
def test_points_below_one(tmp_path, text, expected):
    files = {"r.csv": "method,accuracy\nbaseline,0.800\nours,0.807\n"}
    assert verdicts(tmp_path, text, files=files) == [expected]


MANY = """method,dataset,accuracy,f1
baseline,CIFAR-10,0.7912,0.7744
ours,CIFAR-10,0.8423,0.8301
mixup,CIFAR-10,0.8102,0.8000
dropedge,CIFAR-10,0.8267,0.8120
ours,SVHN,0.9137,0.9012
baseline,SVHN,0.8810,0.8655
"""


@pytest.mark.parametrize("text,expected", [
    ("Ours improves accuracy by 5.1 points on CIFAR-10 over baseline.", "traced"),
    ("Ours improves accuracy on CIFAR-10 by 6.5% over baseline.", "traced"),            # % may be relative
    ("Ours gives a 6.5% relative improvement in accuracy over baseline on CIFAR-10.", "traced"),
    ("This is an improvement in accuracy of 5.1 points over the baseline on CIFAR-10.", "traced"),
    ("Baseline is 5.1 points worse than ours in accuracy on CIFAR-10.", "traced"),
    # both sides named: nobody else's difference counts
    ("Ours improves accuracy by 1.7 points on CIFAR-10 over baseline.", "not found"),    # dropedge - mixup
    ("Ours improves accuracy by 3.2 points on CIFAR-10 over baseline.", "not found"),    # ours - mixup
    ("Ours improves accuracy by 7.1 points on CIFAR-10 over baseline.", "not found"),    # ours: SVHN - CIFAR-10
    # points are differences; "relative" is not a difference
    ("Ours improves accuracy by 6.5 points on CIFAR-10 over baseline.", "not found"),
    ("Ours improves accuracy by 1.1 points on CIFAR-10 over baseline.", "not found"),    # the ratio
    ("Ours gives a 5.1% relative improvement in accuracy over baseline on CIFAR-10.", "not found"),
    # 6.1% is measured from the wrong side
    ("Ours gives a 6.1% relative improvement in accuracy over baseline on CIFAR-10.", "not found"),
    # right size, wrong way round
    ("Baseline improves accuracy by 5.1 points on CIFAR-10 over ours.", "ambiguous"),
    ("Ours lowers accuracy by 5.1 points on CIFAR-10 compared to baseline.", "ambiguous"),
    # a third name in the text: the pair is not settled
    ("Ours, which extends mixup, improves accuracy by 5.1 points on CIFAR-10.", "ambiguous"),
    # neither side named, several could be meant
    ("Our changes yield a gain of 5.1 points on CIFAR-10.", "ambiguous"),
    ("Ours improves accuracy by 5.1 points over baseline.", "ambiguous"),                # which dataset?
])
def test_differences_belong_to_the_named_pair(tmp_path, text, expected):
    assert verdicts(tmp_path, text, files={"r.csv": MANY}) == [expected]


@pytest.mark.parametrize("text,expected", [
    ("Ours reduces latency by 20% compared to baseline.", "traced"),
    ("Ours improves latency by 20% over baseline.", "traced"),
    ("Baseline reduces latency by 25% compared to ours.", "ambiguous"),
])
def test_lower_is_better_for_latency(tmp_path, text, expected):
    assert verdicts(tmp_path, text, files={"r.csv": "method,latency_ms\nbaseline,20\nours,16\n"}) == [expected]


def test_derived_match_among_many_is_not_distinctive(tmp_path):
    rows = "".join(f"m{chr(97 + i)}x,{0.90 - i * 0.004:.3f}\n" for i in range(25))
    text = "Ours improves accuracy by 6.0 points."
    got = run(tmp_path, text, files={"r.csv": "method,accuracy\nours,0.94\n" + rows})
    assert got[0].verdict == "ambiguous" and "nearby values" in got[0].reason


def epochs(values):
    return {"train.log": "\n".join(f"epoch={i} method=ours accuracy={v:.3f}" for i, v in enumerate(values))}


@pytest.mark.parametrize("value,expected", [("77.5", "ambiguous"), ("79.5", "traced"), ("90.0", "not found")])
def test_one_epoch_among_many_is_not_distinctive(tmp_path, value, expected):
    got = run(tmp_path, f"Ours reaches {value}% accuracy.", files=epochs([0.70 + i * 0.005 for i in range(20)]))
    assert got[0].verdict == expected       # the last epoch is what a run is known by
    assert expected != "ambiguous" or "which epoch" in got[0].reason


def test_a_named_epoch_is_settled(tmp_path):
    text = "At epoch 15, ours reaches 77.5% accuracy.\n\nAt epoch 14, ours reaches 77.5% accuracy.\n"
    assert verdicts(tmp_path, text, files=epochs([0.70 + i * 0.005 for i in range(20)])) == ["traced", "ambiguous"]


def test_one_seed_is_not_the_result(tmp_path):
    body = "method,seed,accuracy\nours,0,0.80\nours,1,0.82\nours,2,0.85\n"
    text = "Ours reaches 85.0% accuracy.\n\nOurs reaches 82.3% accuracy.\n\nOurs reaches 85.0% accuracy with seed 2.\n"
    assert verdicts(tmp_path, text, files={"r.csv": body}) == ["ambiguous", "traced", "traced"]


def test_unlabelled_log_lines_are_not_distinctive(tmp_path):
    log = "\n".join(f"method=ours accuracy={0.70 + i * 0.001:.3f}" for i in range(100))
    got = run(tmp_path, "Ours reaches 75.0% accuracy.", files={"train.log": log})
    assert got[0].verdict == "ambiguous" and "nearby values" in got[0].reason


def test_a_summary_file_settles_what_the_log_leaves_open(tmp_path):
    files = {**epochs([0.70 + i * 0.005 for i in range(20)]), "eval.csv": "method,accuracy\nours,0.775\n"}
    assert verdicts(tmp_path, "Ours reaches 77.5% accuracy.", files=files) == ["traced"]


def test_unnamed_runs_are_ambiguous(tmp_path):
    files = {f"exp_{i}.csv": f"dataset,accuracy\nSVHN,0.{70 + 3 * i}\n" for i in range(4)}
    got = run(tmp_path, "We reach 76.0% accuracy on SVHN.\n\nThe exp_2 run reaches 76.0% accuracy on SVHN.\n", files=files)
    assert [r.verdict for r in got] == ["ambiguous", "traced"] and "which run" in got[0].reason


def test_runs_that_agree_are_not_ambiguous(tmp_path):
    files = {f"exp_{i}.csv": "dataset,accuracy\nSVHN,0.76\n" for i in range(3)}
    files["other_data.csv"] = "dataset,accuracy\nMNIST,0.99\n"
    assert verdicts(tmp_path, "We reach 76.0% accuracy on SVHN.", files={k: files[k] for k in ("exp_0.csv", "other_data.csv")}) == ["traced"]


@pytest.mark.parametrize("text, expected", [
    ("Ours shows a 5.0-point accuracy gain over baseline.", "traced"),
    ("Ours shows a 9.0-point accuracy gain over baseline.", "not found"),
])
def test_hyphenated_points_are_a_difference(tmp_path, text, expected):
    files = {"eval.csv": "method,accuracy\nours,0.84\nbaseline,0.79\n"}
    assert verdicts(tmp_path, text, files=files) == [expected]
