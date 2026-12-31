import pytest
"""A table row checked as a whole: where most of it sits together is where all of it should come from."""
from test_layouts import tree, verdicts

GRID = ",mlp,fcn,resnet,encoder,mcnn\n81,6.15,4.02,2.91,3.24,9.07\n251,4.88,1.97,2.14,3.85,8.44\n451,4.47,3.08,1.86,3.69,8.76\n"


def table(*rows, head="Length & mlp & fcn & resnet & encoder & mcnn"):
    return "\\begin{tabular}{lrrrrr}\n" + head + " \\\\\n" + "".join(r + " \\\\\n" for r in rows) + "\\end{tabular}"


def test_a_row_is_traced_even_when_its_label_is_not_in_the_files(tmp_path):
    body = table("short & 6.15 & 4.02 & 2.91 & 3.24 & 9.07", "long & 4.47 & 3.08 & 1.86 & 3.69 & 8.76")
    assert verdicts(tmp_path, {"g.csv": GRID}, body) == ["traced"] * 10


def test_the_odd_number_out_is_wrong_even_if_it_exists_elsewhere(tmp_path):
    body = table("short & 6.15 & 4.02 & 2.14 & 3.24 & 9.07")          # 2.14 belongs to the 251 row
    got = verdicts(tmp_path, {"g.csv": GRID}, body)
    assert got == ["traced", "traced", "wrong context", "traced", "traced"]


def test_a_row_that_fits_two_places_equally_is_left_open(tmp_path):
    twice = GRID + "999,6.15,4.02,2.91,3.24,9.07\n"
    body = table("short & 6.15 & 4.02 & 2.91 & 3.24 & 9.07")
    assert "traced" not in verdicts(tmp_path, {"g.csv": twice}, body)


def test_two_agreeing_cells_are_not_evidence(tmp_path):
    body = table("short & 6.15 & 4.02 & 9.11 & 9.22 & 9.33")
    assert "traced" not in verdicts(tmp_path, {"g.csv": GRID}, body)


def test_columns_work_too_when_the_paper_abbreviates_the_other_side(tmp_path):
    rows = "method,dataset,accuracy\n" + "".join(
        f"{m},{d},{v}\n" for m, vals in [("mlp", [.81, .72, .63, .54]), ("fcn", [.91, .62, .73, .44]),
                                         ("resnet", [.71, .52, .83, .34]), ("encoder", [.61, .92, .43, .24])]
        for d, v in zip(["california", "churn", "house", "adult"], vals))
    body = table("mlp & 81.0 & 72.0", "fcn & 91.0 & 62.0", "resnet & 71.0 & 52.0", "encoder & 61.0 & 92.0",
                 head="Model & CA & CH")
    assert verdicts(tmp_path, {"r.csv": rows}, body) == ["traced"] * 8


def test_a_longer_name_in_a_header_is_not_also_the_shorter_one(tmp_path):
    rows = "method,dataset,accuracy\n" + "".join(
        f"{m},{d},{v}\n" for m, vals in [("weasel", [.81, .72, .63, .54]), ("weasel-v2", [.91, .62, .73, .44])]
        for d, v in zip(["california", "churn", "house", "adult"], vals))
    body = table("california & 91.0", "churn & 62.0", "house & 73.0", "adult & 54.0", head="Data & WEASEL v2")
    assert verdicts(tmp_path, {"r.csv": rows}, body) == ["traced", "traced", "traced", "wrong context"]


def test_one_repeat_is_not_the_average_the_rest_of_the_column_shows(tmp_path):
    folds = lambda rows: "folds:,0,1,2\n" + "".join(f"{d},{a},{b},{c}\n" for d, a, b, c in rows)
    files = {"FCN_accuracy.csv": folds([("california", .80, .82, .84), ("churn", .60, .62, .67), ("house", .70, .71, .75),
                                        ("adult", .50, .55, .57), ("otto", .40, .41, .45)])}
    body = table("california & 82.0", "churn & 63.0", "house & 72.0", "adult & 54.0", "otto & 41.0",
                 head="Data & FCN")          # 41.0 is fold 1; the average is 42.0
    got = verdicts(tmp_path, files, body)
    assert got[:4] == ["traced"] * 4 and got[4] != "traced"


METHODS = "method,dataset,accuracy\n" + "".join(
    f"{m},{d},{v}\n" for m, vals in [("mlp", [.81, .72, .63, .54]), ("fcn", [.91, .62, .73, .44]),
                                     ("resnet", [.71, .52, .83, .34])]
    for d, v in zip(["california", "churn", "house", "adult"], vals))
DATASETS = ["california", "churn", "house", "adult"]


def column_table(first, second, values):
    return table(*(f"{d} & {a} & {b}" for d, (a, b) in zip(DATASETS, values)), head=f"Data & {first} & {second}")


def test_a_column_under_another_methods_name_is_never_traced(tmp_path):
    swapped = [("91.0", "81.0"), ("62.0", "72.0"), ("73.0", "63.0"), ("44.0", "54.0")]
    assert "traced" not in verdicts(tmp_path, {"r.csv": METHODS}, column_table("MLP", "FCN", swapped))


def test_a_compound_name_is_not_the_shorter_one_inside_it(tmp_path):
    values = [("81.0", "91.0"), ("72.0", "62.0"), ("63.0", "73.0"), ("54.0", "44.0")]
    got = verdicts(tmp_path, {"r.csv": METHODS}, column_table("MLP-LR", "FCN", values))
    assert got[0::2] == ["ambiguous"] * 4 and got[1::2] == ["traced"] * 4


def test_two_lines_that_land_on_the_same_results_are_not_both_confirmed(tmp_path):
    body = table("short & 6.15 & 4.02 & 2.91 & 3.24 & 9.07", "long & 6.15 & 4.02 & 2.91 & 3.24 & 9.07",
                 head="Length & mlp & fcn & resnet & encoder & mcnn")
    assert "traced" not in verdicts(tmp_path, {"g.csv": GRID}, body)


def test_the_reason_names_where_the_line_was_matched(tmp_path):
    from citeplumb.check import check_numbers
    root = tree(tmp_path, {"g.csv": GRID})
    paper = tmp_path / "p.tex"
    paper.write_text("\\begin{document}\n" + table("short & 6.15 & 4.02 & 2.91 & 3.24 & 9.07") + "\n\\end{document}\n")
    assert all("g.csv row 2" in c["reason"] for c in check_numbers(paper, root)[0]["claims"])


def test_naming_the_compound_in_the_alias_file_settles_it(tmp_path):
    from citeplumb.check import check_numbers
    root = tree(tmp_path, {"r.csv": METHODS})
    (tmp_path / "citeplumb-aliases.json").write_text('{"mlp": ["MLP-LR"]}')
    values = [("81.0", "91.0"), ("72.0", "62.0"), ("63.0", "73.0"), ("54.0", "44.0")]
    paper = tmp_path / "p.tex"
    paper.write_text("\\begin{document}\n" + column_table("MLP-LR", "FCN", values) + "\n\\end{document}\n")
    section = check_numbers(paper, root, alias_file=tmp_path / "citeplumb-aliases.json")[0]
    assert [c["verdict"] for c in section["claims"]] == ["traced"] * 8


def test_a_column_is_one_place_even_when_each_method_has_its_own_folder(tmp_path):
    import json
    files, rows = {}, []
    for m, vals in [("mlp", [.81, .72, .63, .54]), ("fcn", [.91, .62, .73, .44]), ("resnet", [.71, .52, .83, .34]),
                    ("encoder", [.61, .92, .43, .24]),
                    ("mcnn", [.51, .82, .93, .14])]:
        for d, v in zip(DATASETS, vals):
            files[f"{m}/{d}/report.json"] = json.dumps({"accuracy": v})
    body = table("MLP & 81.0 & 72.0", "FCN & 91.0 & 62.0", "ResNet & 71.0 & 52.0", "Encoder & 61.0 & 92.0", "MCNN & 51.0 & 82.0",
                 head="Model & CA & CH")       # the files never say CA or CH
    assert verdicts(tmp_path, files, body) == ["traced"] * 10
    one_wrong = body.replace("62.0", "72.0")   # FCN on CH is given MLP's number
    got = verdicts(tmp_path, files, one_wrong)
    assert got[3] == "wrong context" and got.count("traced") == 9


def test_the_same_value_stored_under_two_keys_is_not_two_places(tmp_path):
    import json
    files = {f"{m}/{d}/report.json": json.dumps({"accuracy": v, "score": v})
             for m, vals in [("mlp", [.81, .72]), ("fcn", [.91, .62]), ("resnet", [.71, .52]),
                             ("encoder", [.61, .92]), ("mcnn", [.51, .82])]
             for d, v in zip(DATASETS, vals)}
    body = table("MLP & 81.0 & 72.0", "FCN & 91.0 & 62.0", "ResNet & 71.0 & 52.0", "Encoder & 61.0 & 92.0",
                 "MCNN & 51.0 & 82.0", head="Model & CA & CH")
    assert verdicts(tmp_path, files, body) == ["traced"] * 10


def row_labelled_folders():
    sets = ["adult", "beef", "coffee", "dodger", "earth"]
    blob, linear = [.611, .622, .633, .644, .655], [.711, .722, .733, .744, .755]
    files = {f"mlpq/{d}/{folder}/report.json": '{"accuracy": %s}' % v
             for folder, values in [("one_blob_evaluation", blob), ("0_evaluation", linear)] for d, v in zip(sets, values)}

    def table(first, second):
        rows = "".join(f"MLP-Q ({name}) & {' & '.join(map(str, values))} \\\\\n" for name, values in [(first, blob), (second, linear)])
        return "\\begin{tabular}{lrrrrr}\nMethod & " + " & ".join(sets) + " \\\\\n" + rows + "\\end{tabular}"

    return files, table


def test_rows_labelled_as_their_folders_say_are_traced(tmp_path):
    files, table = row_labelled_folders()
    assert verdicts(tmp_path, files, table("one-blob", "piecewise linear"))[:5] == ["traced"] * 5


@pytest.mark.xfail(strict=True, reason="known hole: swapped row labels can still come back traced; see Known limits in README")
def test_numbers_from_a_folder_another_line_names_are_not_confirmed_under_this_one(tmp_path):
    files, table = row_labelled_folders()
    assert "traced" not in verdicts(tmp_path, files, table("piecewise linear", "one-blob"))[:5]
