"""Column headers like CA and CH, read from the dataset names the results use."""
from test_layouts import tree, verdicts

from citeplumb.check import check_numbers

CSV = "method,dataset,accuracy\n" + "".join(
    f"{m},{d},{v}\n" for m, vals in [("mlp", [.81, .72, .63]), ("fcn", [.91, .62, .73])]
    for d, v in zip(["california", "churn", "adult"], vals))


def table(head, *rows):
    return "\\begin{tabular}{lrrr}\n" + head + " \\\\\n" + "".join(r + " \\\\\n" for r in rows) + "\\end{tabular}"


def test_abbreviated_headers_are_read_and_listed(tmp_path):
    body = table("Model & CA & CH & AD", "MLP & 81.0 & 72.0 & 63.0", "FCN & 91.0 & 62.0 & 73.0")
    assert verdicts(tmp_path, {"r.csv": CSV}, body) == ["traced"] * 6
    note = check_numbers(tmp_path / "p.tex", tmp_path / "res")[0]["note"]
    assert "CA = california" in note and "CH = churn" in note


def test_swapped_abbreviations_are_caught(tmp_path):
    body = table("Model & CH & CA & AD", "MLP & 81.0 & 72.0 & 63.0", "FCN & 91.0 & 62.0 & 73.0")
    got = verdicts(tmp_path, {"r.csv": CSV}, body)
    assert got == ["wrong context", "wrong context", "traced"] * 2


def test_two_capitals_are_not_evidence_and_ambiguous_prefixes_are_left_alone(tmp_path):
    body = table("Model & CA & CH & Total", "MLP & 72.0 & 81.0 & 9.9")          # only two abbreviations
    assert "wrong context" not in verdicts(tmp_path, {"r.csv": CSV}, body)
    twice = CSV + "mlp,cars,0.5\n"                                              # CA could now be two things
    body = table("Model & CA & CH & AD", "MLP & 81.0 & 72.0 & 63.0")
    tree(tmp_path, {"r.csv": twice})
    assert "CA =" not in (check_numbers(tmp_path / "p.tex", tmp_path / "res")[0].get("note") or "")
