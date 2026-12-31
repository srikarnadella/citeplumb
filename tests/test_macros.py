import time

import pytest

from citeplumb import tex
from citeplumb.check import check_numbers
from citeplumb.cites.extract import extract, files

CSV = "method,accuracy\nours,0.8423\nbaseline,0.7912\n"


def check(tmp_path, body, preamble="", **others):
    for name, text in others.items():
        (tmp_path / f"{name}.tex").write_text(text)
    (tmp_path / "p.tex").write_text(f"\\documentclass{{article}}\n{preamble}\n\\begin{{document}}\n{body}\n\\end{{document}}\n")
    (tmp_path / "r.csv").write_text(CSV)
    section, _, _ = check_numbers(tmp_path / "p.tex", tmp_path / "r.csv")
    return [(c["text"], c["line"], c["verdict"]) for c in section["claims"]], section["warnings"]


@pytest.mark.parametrize("definition", [
    r"\newcommand{\acc}{84.2}", r"\newcommand\acc{84.2}", r"\newcommand*{\acc}{84.2}", r"\providecommand{\acc}{84.2}",
    r"\renewcommand{\acc}{84.2}", r"\def\acc{84.2}", r"\newcommand{\acc}{84.2\xspace}", r"\newcommand{\acc}{\ensuremath{84.2}}",
    r"\newcommand{\inner}{84.2}\newcommand{\acc}{\inner}", "\\newcommand{\\acc}{%\n84.2%\n}",
])
def test_result_macros_are_read(tmp_path, definition):
    found, warnings = check(tmp_path, "First.\n\nOurs reaches \\acc{}\\% accuracy.\n\n"
                            "\\begin{tabular}{ll}\nMethod & Accuracy (\\%) \\\\\nours & \\acc \\\\\n\\end{tabular}", definition)
    n = definition.count("\n")
    assert found == [("84.2%", 6 + n, "traced"), ("84.2", 10 + n, "traced")] and not warnings


def test_macros_from_a_file_input_in_the_preamble(tmp_path):
    macros = "% \\newcommand{\\acc}{11.1}\n\\newcommand{\\acc}{79.1}\n"
    found, warnings = check(tmp_path, "Ours reaches \\acc\\% accuracy.", "\\input{results_macros}", results_macros=macros)
    assert found == [("79.1%", 4, "wrong context")] and not warnings      # and the definition itself is no claim
    assert [p.name for p in files(tmp_path / "p.tex")] == ["p.tex"]


def test_macros_defined_and_used_across_included_files(tmp_path):
    found, _ = check(tmp_path, "\\input{defs}\n\\input{sec}", defs="\\def\\acc{84.2}\n", sec="Text.\n\nOurs reaches \\acc\\% accuracy.\n")
    assert found == [("84.2%", 3, "traced")]


def test_two_definitions_are_not_guessed_between(tmp_path):
    found, warnings = check(tmp_path, "Ours reaches \\acc\\% accuracy.", "\\newcommand{\\acc}{84.2}\n\\renewcommand{\\acc}{79.1}")
    assert found == [] and any("\\acc" in w and "more than one" in w for w in warnings)


def test_a_redefined_setting_is_no_warning(tmp_path):
    body = "\\renewcommand{\\arraystretch}{1.2}\nOurs reaches 84.2\\% accuracy.\n\\renewcommand{\\arraystretch}{1.4}\n"
    found, warnings = check(tmp_path, body)
    assert found == [("84.2%", 5, "traced")] and not warnings


def test_unused_and_argument_macros_are_left_alone(tmp_path):
    found, warnings = check(tmp_path, "Ours reaches 84.2\\% accuracy \\\\acc.",
                            "\\newcommand{\\acc}{1.5}\n\\newcommand{\\red}[1]{\\color{red} 99.9 #1}\n\\def\\two#1{77.7}")
    assert [f[0] for f in found] == ["84.2%"] and not warnings


def test_loops_and_bombs_are_bounded(tmp_path):
    names = "abcdefghijklmnopqrstuvwxyz"
    bomb = "\\def\\a{1.5 1.5 1.5}\n" + "\n".join(f"\\def\\{y}{{{(chr(92) + x + ' ') * 9}}}" for x, y in zip(names, names[1:]))
    start = time.time()
    text = tex.expand("\\z \\loop \\self " * 200, tex.definitions([bomb + "\\def\\loop{\\pool}\\def\\pool{\\loop}\\def\\self{\\self}"], []))
    assert len(text) < 100_000 and time.time() - start < 2
    many = tex.expand("\\big " * 100_000, {"big": "9" * tex.MAX_VALUE})
    assert len(many) < tex.MAX_ADDED * 2


def test_macros_outside_the_paper_folder_are_not_read(tmp_path):
    (tmp_path / "secret.tex").write_text("\\newcommand{\\acc}{84.2}")
    (tmp_path / "paper").mkdir()
    found, warnings = check(tmp_path / "paper", "Ours reaches \\acc\\% accuracy.", "\\input{../secret}")
    assert found == [] and "outside" in warnings[0]
    (tmp_path / "paper" / "link.tex").symlink_to(tmp_path / "secret.tex")
    found, warnings = check(tmp_path / "paper", "Ours reaches \\acc\\% accuracy.", "\\input{link}")
    assert found == [] and "outside" in warnings[0]


def test_missing_preamble_files(tmp_path):
    assert any("gone" in w for w in check(tmp_path, "Text.", "\\input{gone}")[1])
    assert not any("glyph" in w for w in check(tmp_path, "Text.", "\\input{glyphtounicode}")[1])


def test_citing_sentences_show_macro_values(tmp_path):
    (tmp_path / "p.tex").write_text("\\newcommand{\\acc}{71.3}\n\\newcommand{\\prior}{Smith~\\cite{smith}}\n\\begin{document}\n"
                                    "\\prior{} reached \\acc\\% accuracy.\n\\end{document}")
    found, = extract(tmp_path / "p.tex", [])
    assert (found.sentence, found.keys, found.line) == ("Smith [smith] reached 71.3% accuracy.", ["smith"], 4)
