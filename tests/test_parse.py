from citeplumb.cites.bib import parse_bib
from citeplumb.cites.extract import extract

TEX = r"""\documentclass{article}
\newcommand{\x}{\cite{preamble}}
\begin{document}
\section{Intro}
Deep nets work well, e.g. on images, as in Fig. 2~\citep[see][p.~3]{a,b}. This has no cite.
% A commented claim~\cite{commented}.
\citet{c} report a 5\% gain. Water is wet. \citep{d} Another sentence follows.
\begin{itemize}
\item First item \cite{e}
\item Second item \textcite{f}
\end{itemize}
\nocite{zzz}
\input{more}
\end{document}
"""


def test_tex(tmp_path):
    (tmp_path / "p.tex").write_text(TEX)
    (tmp_path / "more.tex").write_text("Included claim \\cite{g}.\n")
    found = extract(tmp_path / "p.tex", [])
    assert [c.keys for c in found] == [["a", "b"], ["c"], ["d"], ["e"], ["f"], ["g"]]
    assert found[0].sentence == "Deep nets work well, e.g. on images, as in Fig. 2 [a, b]."
    assert found[0].line == 5
    assert found[1].sentence == "[c] report a 5% gain."
    assert found[1].line == 7
    assert found[2].sentence == "Water is wet [d]."
    assert found[5].file == "more.tex"


def test_input_cannot_leave_the_paper_folder(tmp_path):
    (tmp_path / "paper").mkdir()
    (tmp_path / "secret.tex").write_text("Secret \\cite{s}.")
    (tmp_path / "paper" / "p.tex").write_text("\\input{../secret}")
    warnings = []
    assert extract(tmp_path / "paper" / "p.tex", warnings) == []
    assert "outside" in warnings[0]


def test_markdown(tmp_path):
    (tmp_path / "p.md").write_text(
        "# Title\n\nCats sleep a lot [@cat; see @dog, p. 2]. Mail me@example.com.\n\n"
        "```\nnot this [@code]\n```\n\n- A *bold* point [@x].\n")
    found = extract(tmp_path / "p.md", [])
    assert [c.keys for c in found] == [["cat", "dog"], ["x"]]
    assert found[0].line == 3
    assert found[1].sentence == "A bold point [x]."


def test_bib():
    bib = parse_bib('@string{v = "x"}\n@article{k1, title = {A {Nested} Title}, year = 2020,\n'
                    ' eprint="2101.00001", url={https://arxiv.org/abs/2101.00001}}\n@misc(k2, note = "n")')
    assert bib["k1"]["title"] == "A Nested Title"
    assert bib["k1"]["eprint"] == "2101.00001"
    assert set(bib) == {"k1", "k2"}
