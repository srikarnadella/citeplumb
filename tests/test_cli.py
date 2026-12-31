import json
from pathlib import Path

from citeplumb.cli import main

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "citeplumb" / "example"
DEMO = str(EXAMPLE / "demo_claude.py")


def run(tmp_path, *extra, paper=None, claude=DEMO):
    code = main([str(paper or EXAMPLE / "paper.tex"), "--no-fetch", "--claude-bin", claude,
                 "--out", str(tmp_path), *extra])
    return code, json.loads((tmp_path / "report.json").read_text())


def test_example_end_to_end(tmp_path, capsys):
    code, report = run(tmp_path, "--sources", str(EXAMPLE / "sources"), "--results", str(EXAMPLE / "results"))
    assert code == 1 and report["citations"]["calls"] == 3 and report["example"]
    assert report["citations"]["counts"] == {"not_supported": 1, "partly": 1, "couldnt_check": 1, "supported": 1}
    assert report["numbers"]["counts"] == {"wrong context": 3, "not found": 1, "ambiguous": 0, "traced": 8}
    out = capsys.readouterr().out
    assert "COULDN'T CHECK" in out and "EXAMPLE" in out and "6 of 16 claims need another look" in out
    page = (tmp_path / "report.html").read_text()
    assert "scripted sample data" in page and "6 of 16 claims need another look" in page


def test_one_check_when_the_other_input_is_missing(tmp_path, capsys):
    sources, results = str(EXAMPLE / "sources"), str(EXAMPLE / "results")
    _, report = run(tmp_path, "--sources", sources)
    assert report["numbers"] is None and "No results" in report["not_run"]["numbers"]
    assert "Numbers: not checked. No results" in capsys.readouterr().out
    lone = tmp_path / "lone.md"             # no .bib beside it
    lone.write_text("Our method reaches 84.2% accuracy on CIFAR-10 [@k].")
    code, report = run(tmp_path, "--results", results, paper=lone, claude="/nonexistent")
    assert code == 0 and report["citations"] is None and "no citations were checked" in report["not_run"]["citations"]
    assert "no citations were checked" in (tmp_path / "report.html").read_text()
    assert main([str(lone), "--out", str(tmp_path / "x")]) == 3 and not (tmp_path / "x").exists()
    assert main([str(lone), "--only", "numbers"]) == 3


def test_call_cap_and_dry_run(tmp_path):
    sources = str(EXAMPLE / "sources")
    _, report = run(tmp_path, "--sources", sources, "--max-calls", "1")
    assert report["citations"]["calls"] == 1
    assert sum("call cap" in r["reason"] for r in report["citations"]["claims"]) == 2
    code, report = run(tmp_path, "--sources", sources, "--dry-run")
    assert code == 2 and report["citations"]["calls"] == 0 and report["citations"]["counts"]["couldnt_check"] == 4


def test_nothing_checked_is_not_a_pass(tmp_path):
    (tmp_path / "p.tex").write_text("No citations here.")
    code, report = run(tmp_path, "--sources", str(EXAMPLE / "sources"), "--results", str(EXAMPLE / "results"),
                       paper=tmp_path / "p.tex")
    assert code == 2 and report["status"] == "unsettled"
    assert "Nothing was checked" in (tmp_path / "report.html").read_text()


def test_bad_input(tmp_path):
    assert main([str(tmp_path / "missing.tex")]) == 3
    assert main(["paper.docx"]) == 3


def test_included_files_are_checked_too(tmp_path):
    (tmp_path / "main.tex").write_text("\\begin{document}\\input{sec/res}\\input{gone}\\end{document}")
    (tmp_path / "sec").mkdir()
    (tmp_path / "sec" / "res.tex").write_text("Text.\n\nThe accuracy of our method on CIFAR-10 is 0.830.\n")
    code, report = run(tmp_path, "--results", str(EXAMPLE / "results"), paper=tmp_path / "main.tex")
    claim, = report["numbers"]["claims"]
    assert code == 1 and (claim["file"], claim["line"], claim["verdict"]) == ("res.tex", 3, "wrong context")
    assert any("gone" in w for w in report["numbers"]["warnings"])


def test_a_number_from_the_cited_source(tmp_path):
    (tmp_path / "sources").mkdir()
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "r.csv").write_text("method,accuracy\nours,0.8423\n")
    (tmp_path / "sources" / "a.txt").write_text("The earlier system reached an accuracy of 71.3 percent on the test set.")
    paper = tmp_path / "p.md"
    paper.write_text("The earlier system reached 71.3% accuracy [@a].\n\nIt reached 66.6% accuracy [@a].\n\n"
                     "It reached 55.5% accuracy [@b].\n\nWe reach 44.4% accuracy.\n")
    _, report = run(tmp_path, "--sources", str(tmp_path / "sources"), "--results", str(tmp_path / "results"), paper=paper)
    found, absent, unread, plain = report["numbers"]["claims"]
    assert found["verdict"] == "ambiguous" and "source cited here (a) contains this number" in found["reason"]
    assert absent["verdict"] == "not found" and "not found in that text" in absent["reason"]
    assert unread["verdict"] == "not found" and "not available" in unread["reason"]
    assert plain["reason"] == "no result rounds to this value"


def test_folder_named_after_a_method(tmp_path):
    (tmp_path / "res" / "ours").mkdir(parents=True)
    (tmp_path / "res" / "ours" / "eval.csv").write_text("method,accuracy\nours,0.8423\nbaseline,0.7912\n")
    (tmp_path / "p.tex").write_text("Our method reaches 84.2\\% accuracy \\textcite{b2}, which is 5.1 points better than "
                                    "the baseline.")
    code, report = run(tmp_path, "--results", str(tmp_path / "res"), "--only", "numbers", paper=tmp_path / "p.tex")
    claims = report["numbers"]["claims"]
    assert code == 0 and [c["verdict"] for c in claims] == ["traced", "traced"] and "b2" not in claims[0]["context"]


def test_html_escapes_source_text(tmp_path):
    evil = '<script>alert(1)</script>"><img src=x>'
    (tmp_path / "p.md").write_text(evil + " reaches accuracy 0.9 [@k].")
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "k.txt").write_text("some text " * 5 + evil)
    (tmp_path / "r.csv").write_text("method,accuracy\n<script>x</script>,0.9\n")
    run(tmp_path, "--sources", str(tmp_path / "s"), "--results", str(tmp_path / "r.csv"), paper=tmp_path / "p.md")
    page = (tmp_path / "report.html").read_text()
    assert "<script" not in page and "<img" not in page and "&lt;script&gt;" in page
