import json
from pathlib import Path

import pytest

from citeplumb import aliases
from citeplumb.cites.judge import ClaudeJudge
from citeplumb.cli import main
from citeplumb.mcpserver import Project, ToolError
from citeplumb.mcptools import Tools

FAKE = str(Path(__file__).parent / "fake_claude.py")
FILES = {"exp_017": 0.8423, "exp_018": 0.7912}
TEXT = "The large model reaches 84.2% accuracy on CIFAR-10.\n\nThe large model reaches 79.1% accuracy on CIFAR-10.\n"


@pytest.fixture
def paper(tmp_path):
    (tmp_path / "res").mkdir()
    for name, value in FILES.items():
        (tmp_path / "res" / f"{name}.csv").write_text(f"dataset,accuracy\nCIFAR-10,{value}\n")
    (tmp_path / "p.md").write_text(TEXT)
    return tmp_path / "p.md"


def run(paper, *extra):
    out = paper.parent / "out"
    code = main([str(paper), "--results", str(paper.parent / "res"), "--out", str(out), *extra])
    return code, json.loads((out / "report.json").read_text())["numbers"] if code != 3 else None


def verdicts(section):
    return [c["verdict"] for c in section["claims"]]


def save(folder, names, file=aliases.FILE):
    (folder / file).write_text(json.dumps(names))
    return str(folder / file)


def test_an_alias_connects_a_renamed_run(paper, capsys):
    assert verdicts(run(paper)[1]) == ["ambiguous", "ambiguous"]
    save(paper.parent, {"exp_017": ["the large model"]})
    section = run(paper)[1]
    assert verdicts(section) == ["traced", "wrong context"]
    assert section["aliases"] == {"exp_017": ["the large model"]}
    assert "exp_017 = the large model" in capsys.readouterr().out     # what was taken on trust is shown
    assert "exp_017 = the large model" in (paper.parent / "out" / "report.html").read_text()


def test_alias_file_by_flag(paper):
    assert verdicts(run(paper, "--aliases", save(paper.parent, {"exp_018": ["the large model"]}, "mine.json"))[1]) == [
        "wrong context", "traced"]
    assert run(paper, "--aliases", str(paper.parent / "gone.json"))[0] == 3


@pytest.mark.parametrize("names", [
    ["x"], {"exp_017": "the large model"}, {"exp_017": [1]}, {"exp_017": ["84.2"]},
    {"exp_017": ["the large model"], "exp_018": ["The Large Model"]},       # one name for two runs
    {"exp_017": ["exp 018"]},                                                # already the name of another run
])
def test_bad_aliases_are_refused(paper, names, capsys):
    save(paper.parent, names)
    assert run(paper)[0] == 3 and aliases.FILE in capsys.readouterr().err


def test_an_alias_for_nothing_is_reported(paper):
    save(paper.parent, {"exp_999": ["the large model"]})
    assert any("exp_999" in w for w in run(paper)[1]["warnings"])


def test_numeric_run_names_can_be_aliased(paper):
    (paper.parent / "res" / "017").mkdir()
    (paper.parent / "res" / "exp_017.csv").rename(paper.parent / "res" / "017" / "eval.csv")
    save(paper.parent, {"017": ["the large model"]})
    assert verdicts(run(paper)[1])[0] == "traced"


def test_aliases_over_mcp(paper, tmp_path):
    t = Tools(Project(str(paper.parent)))
    args = {"paper": "p.md", "results": "res"}
    assert t.check_numbers(args)["summary"]["traced"] == 0
    save(paper.parent, {"exp_017": ["the large model"]}, "mine.json")
    out = t.check_numbers({**args, "aliases": "mine.json"})
    assert out["summary"]["traced"] == 1 and out["aliases"] == {"exp_017": ["the large model"]}
    save(paper.parent, {"exp_017": ["the large model"]})
    assert t.check_numbers(args)["summary"]["traced"] == 1
    assert t.write_report(args)["numbers"]["traced"] == 1


def test_mcp_aliases_stay_inside_the_project(paper):
    project = paper.parent / "project"
    project.mkdir()
    (paper.parent / "res").rename(project / "res")
    paper.rename(project / "p.md")
    outside = save(paper.parent, {"exp_017": ["the large model"]}, "outside.json")
    t = Tools(Project(str(project)))
    with pytest.raises(ToolError, match="outside the project"):
        t.check_numbers({"paper": "p.md", "results": "res", "aliases": "../outside.json"})
    (project / aliases.FILE).symlink_to(outside)
    with pytest.raises(ToolError, match="outside the project"):
        t.check_numbers({"paper": "p.md", "results": "res"})


# ---- suggestions

def suggest(paper, monkeypatch, reply, *answers):
    log = paper.parent / "log"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", json.dumps(reply))
    replies = iter(answers)

    def ask(prompt=""):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError
    monkeypatch.setattr("builtins.input", ask)
    code = main(["aliases", str(paper), "--results", str(paper.parent / "res"), "--claude-bin", FAKE])
    sent = json.loads(log.read_text().splitlines()[-1])["stdin"] if log.exists() else None
    file = paper.parent / aliases.FILE
    return code, sent, json.loads(file.read_text()) if file.exists() else None


GOOD = [{"name": "exp_017", "phrase": "The large model"}]


def test_suggestions_are_saved_only_after_a_yes(paper, monkeypatch):
    assert suggest(paper, monkeypatch, GOOD, "y", "n")[2] is None
    assert suggest(paper, monkeypatch, GOOD, "y")[2] is None                 # no answer is a no
    assert suggest(paper, monkeypatch, GOOD, "y", "y")[2] == {"exp_017": ["The large model"]}


def test_nothing_is_sent_without_a_yes(paper, monkeypatch, capsys):
    code, sent, saved = suggest(paper, monkeypatch, GOOD, "n")
    assert sent is None and saved is None
    assert "exp_017" in capsys.readouterr().out      # it showed what it would send


def test_only_names_are_sent(paper, monkeypatch):
    (paper.parent / "res" / "notes.csv").write_text("method,note,accuracy\nexp_020,secret remark,0.5555\nbest 91.7% run,x,0.6\n")
    paper.write_text(TEXT + "\nOur 84.2 accuracy model is the 84.2% model. The model with 0.31 loss is old.\n")
    _, sent, _ = suggest(paper, monkeypatch, [], "y")
    assert "exp_017" in sent and "large model" in sent and "exp_020" in sent
    for value in ("84.2", "79.1", "0.84", "0.31", "0.5555", "91.7", "secret remark", "reaches"):
        assert value not in sent


def test_made_up_suggestions_are_dropped(paper, monkeypatch, capsys):
    reply = [{"name": "exp_999", "phrase": "The large model"}, {"name": "exp_017", "phrase": "never in the paper"}, "x", {"name": 3}]
    assert suggest(paper, monkeypatch, reply, "y", "y", "y")[2] is None
    assert "no suggestions" in capsys.readouterr().out.lower()


def test_confirmed_aliases_are_kept(paper, monkeypatch):
    save(paper.parent, {"exp_018": ["the small model"]})
    assert suggest(paper, monkeypatch, GOOD, "y", "y")[2] == {"exp_018": ["the small model"], "exp_017": ["The large model"]}


def test_a_clash_with_a_saved_alias_is_refused(paper, monkeypatch):
    save(paper.parent, {"exp_018": ["the large model"]})
    code, _, saved = suggest(paper, monkeypatch, GOOD, "y", "y")
    assert code == 3 and saved == {"exp_018": ["the large model"]}
