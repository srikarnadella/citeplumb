from scripts.results_table import ROOT, build_blocks, fill, leaks, rows


def test_rows_come_from_the_saved_output():
    got = {r[0]: r[1:4] for r in rows()}
    assert got["Citations: model reads the abstract"] == ["69 of 73", "1 of 73", "11 of 24"]
    assert got["Numbers, two real papers: run folders, reported runs only"] == ["103 of 131", "0 of 131", "0 of 131"]
    assert got["For comparison, model answering from memory"][0] == "48 of 73"


def test_the_claude_comparison_is_in_the_table():
    assert rows()[-1][1:6] == ["131 of 131", "0 of 131", "0 of 131", "131 of 131", "2026-12-23, earlier version"]


def test_readme_and_site_are_up_to_date():
    for name, blocks in build_blocks().items():
        text = (ROOT / name).read_text()
        assert fill(text, blocks) == text, f"run: uv run python -m scripts.results_table --write ({name})"


def test_planted_error_counts_on_whole_papers():
    text = leaks()
    assert "0 of 289 changed values" in text
    assert "0 of 366 numbers under swapped column headings" in text
    assert "58 of 655 numbers under swapped row labels" in text
