"""Choosing which result folders the paper reports."""
import json

import pytest

from citeplumb.check import check_numbers


def results(tmp_path):
    for dataset, (a, b) in {"adiac": (0.81, 0.91), "beef": (0.62, 0.72)}.items():
        for config, value in (("default", a), ("tuned", b)):
            folder = tmp_path / "res" / dataset / "mlp" / config
            folder.mkdir(parents=True)
            (folder / "stats.json").write_text(json.dumps({"accuracy": value}))
    (tmp_path / "res" / "beef" / "mlp" / "notes.csv").write_text("method,dataset,accuracy\nfcn,beef,0.55\n")
    return tmp_path / "res"


def paper(tmp_path, text):
    path = tmp_path / "p.tex"
    path.write_text("\\begin{document}\n" + text + "\n\\end{document}\n")
    return path


def test_two_versions_are_offered_and_nothing_is_chosen_for_you(tmp_path):
    section = check_numbers(paper(tmp_path, "The accuracy of MLP on Adiac is 91.0\\%."), results(tmp_path))[0]
    assert section["versions"] == ["default", "tuned"] and section["runs"] == []
    assert section["claims"][0]["verdict"] == "ambiguous"


def test_the_chosen_folder_settles_it_and_the_report_says_so(tmp_path):
    text = "The accuracy of MLP on Adiac is 91.0\\%. The accuracy of MLP on Beef is 62.0\\%."
    section = check_numbers(paper(tmp_path, text), results(tmp_path), runs=["tuned"])[0]
    first, second = (c["verdict"] for c in section["claims"])
    assert first == "traced" and second != "traced"      # 62.0 is the default run
    assert section["runs"] == ["tuned"] and "tuned" in section["note"]


def test_files_that_do_not_compete_are_still_read(tmp_path):
    section = check_numbers(paper(tmp_path, "The accuracy of FCN on Beef is 55.0\\%."), results(tmp_path),
                            runs=["tuned"])[0]
    assert section["claims"][0]["verdict"] == "traced"


def test_a_folder_that_is_not_there_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="turned"):
        check_numbers(paper(tmp_path, "91.0\\%"), results(tmp_path), runs=["turned"])


def test_command_line_takes_the_choice(tmp_path, capsys):
    from citeplumb.cli import main
    root = results(tmp_path)
    source = paper(tmp_path, "The accuracy of MLP on Adiac is 91.0\\%.")
    main([str(source), "--results", str(root), "--only", "numbers", "--runs", "tuned", "--out", str(tmp_path / "out")])
    section = json.loads((tmp_path / "out" / "report.json").read_text())["numbers"]
    assert section["counts"]["traced"] == 1 and section["runs"] == ["tuned"]


def test_single_files_are_not_offered_as_versions(tmp_path):
    # files side by side are often different collections of datasets; dropping the rest would lose real results
    root = tmp_path / "res"
    root.mkdir()
    (root / "results-uea.csv").write_text("method,dataset,accuracy\nmlp,adiac,0.81\n")
    (root / "results-mts.csv").write_text("method,dataset,accuracy\nmlp,adiac,0.91\nfcn,beef,0.72\n")
    source = paper(tmp_path, "The accuracy of MLP on Adiac is 91.0\\%.")
    assert check_numbers(source, root)[0]["versions"] == []
    with pytest.raises(ValueError, match="results-uea"):
        check_numbers(source, root, runs=["results-uea"])


def test_ticking_never_accuses_a_number_that_another_table_takes_from_the_other_version(tmp_path):
    text = "The accuracy of MLP on Beef is 62.0\\%."          # the default run, reported on purpose
    got = check_numbers(paper(tmp_path, text), results(tmp_path), runs=["tuned"])[0]["claims"][0]
    assert got["verdict"] == "ambiguous" and "left out" in got["reason"]


def test_an_odd_number_in_a_row_of_the_ticked_version_is_still_called_wrong(tmp_path):
    root = tmp_path / "res"
    names = ["adiac", "beef", "car", "coffee", "computers"]
    for i, dataset in enumerate(names):
        for config, value in (("default", 0.51 + i / 100), ("tuned", 0.81 + i / 100)):
            folder = root / dataset / "mlp" / config
            folder.mkdir(parents=True)
            (folder / "stats.json").write_text(json.dumps({"accuracy": value}))
    body = ("\\begin{tabular}{lrrrrr}\nModel & adiac & beef & car & coffee & computers \\\\\n"
            "MLP & 81.0 & 82.0 & 83.0 & 84.0 & 55.0 \\\\\n\\end{tabular}")      # 55.0 is the default run
    got = [c["verdict"] for c in check_numbers(paper(tmp_path, body), root, runs=["tuned"])[0]["claims"]]
    assert got[:4] == ["traced"] * 4 and got[4] in ("wrong context", "not found")
