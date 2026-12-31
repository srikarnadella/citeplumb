"""Result files shaped the way benchmark repositories publish them."""
from citeplumb.check import check_numbers
from citeplumb.check import check_numbers
from citeplumb.nums.index import build_index


def tree(tmp_path, files):
    for name, text in files.items():
        (tmp_path / "res" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "res" / name).write_text(text)
    return tmp_path / "res"


def verdicts(tmp_path, files, body):
    paper = tmp_path / "p.tex"
    paper.write_text("\\begin{document}\n" + body.replace("%", "\\%") + "\n\\end{document}\n")
    return [c["verdict"] for c in check_numbers(paper, tree(tmp_path, files))[0]["claims"]]


def test_classifier_name_and_dataset_name_headers_are_method_and_dataset(tmp_path):
    csv = "classifier_name,dataset_name,accuracy\nfcn,Adiac,0.861\nmlp,Adiac,0.382\n"
    assert verdicts(tmp_path, {"r.csv": csv}, "The accuracy of FCN on Adiac is 86.1%.") == ["traced"]


def test_a_grid_of_datasets_by_methods_with_spreads(tmp_path):
    csv = ",MLP,FCN\nAdiac,38.2(1.9),86.1(0.7)\nBeef,72.0(2.8),67.3(4.0)\n"
    records = build_index(tree(tmp_path, {"grid.csv": csv}))[0]
    cell = [r for r in records if r.value == 86.1]
    assert cell and {"adiac", "fcn"} <= set(cell[0].facets.values())
    assert [r.facets.get("stat") for r in records if r.value == 0.7] == ["std"]
    body = "\\begin{tabular}{lrr}\nDataset & MLP & FCN \\\\\nAdiac & 38.2 & 86.1 \\\\\nBeef & 72.0 & 38.2 \\\\\n\\end{tabular}"
    assert verdicts(tmp_path, {"grid.csv": csv}, body) == ["traced", "traced", "traced", "wrong context"]


def test_a_grid_of_datasets_by_resample_number_is_averaged(tmp_path):
    fcn = "folds:,0,1,2\nAdiac,0.80,0.82,0.84\nBeef,0.60,0.62,0.64\n"
    mlp = "folds:,0,1,2\nAdiac,0.40,0.42,0.44\nBeef,0.70,0.72,0.74\n"
    files = {"FCN_accuracy.csv": fcn, "MLP_accuracy.csv": mlp}
    assert verdicts(tmp_path, files, "The accuracy of FCN on Adiac is 82.0%.") == ["traced"]
    assert verdicts(tmp_path, files, "The accuracy of MLP on Adiac is 82.0%.") == ["wrong context"]


def test_one_side_of_a_grid_is_one_field(tmp_path):
    long = "classifier_name,dataset_name,accuracy\nfcn,Adiac,0.861\n"
    records = build_index(tree(tmp_path, {"long.csv": long, "grid.csv": ",FCN,TimeCNN\nBeef,67.3,80.0\n"}))[0]
    assert [r.facets.get("method") for r in records if r.value == 80.0] == ["timecnn"]


def test_a_summary_over_groups_is_not_asked_which_dataset(tmp_path):
    files = {"long.csv": "classifier_name,dataset_name,value\nfcn,Adiac,0.1\nfcn,Beef,0.2\nmlp,Beef,0.3\n",
             "themes.csv": ",FCN,MLP\nDEVICE,40.0,20.0\nECG,75.0,12.5\n"}
    body = "\\begin{tabular}{lrr}\nTheme & FCN & MLP \\\\\nDEVICE & 40.0 & 20.0 \\\\\nECG & 75.0 & 12.5 \\\\\n\\end{tabular}"
    assert verdicts(tmp_path, files, body) == ["traced"] * 4


def test_a_number_that_names_no_dataset_is_not_called_wrong(tmp_path):
    files = {"r.csv": "method,dataset,accuracy\nfcn,adiac,0.861\nfcn,beef,0.673\nmlp,adiac,0.382\nmlp,beef,0.861\n"}
    assert verdicts(tmp_path, files, "Across all problems, FCN reaches an accuracy of 38.2%.") == ["ambiguous"]
    assert verdicts(tmp_path, files, "On adiac, FCN reaches an accuracy of 38.2%.") == ["wrong context"]


def test_a_column_printed_in_other_units_is_not_called_missing(tmp_path):
    csv = "method,dataset,rmse\n" + "".join(f"{m},house,{v}\nmlp,boston,3.3\n" for m, v in
                                             [("mlp", 41230.0), ("fcn", 42310.0), ("resnet", 40120.0), ("encoder", 43140.0)])
    body = ("\\begin{tabular}{lr}\nModel & HO \\\\\nMLP & 4.123 \\\\\nFCN & 4.231 \\\\\nResNet & 4.012 \\\\\n"
            "Encoder & 3.201 \\\\\n\\end{tabular}")
    assert verdicts(tmp_path, {"r.csv": csv}, body) == ["ambiguous"] * 4
    # one odd number in a column that is otherwise there as written is still missing
    body = body.replace("HO", "boston").replace("4.123", "3.3").replace("4.231", "3.3").replace("4.012", "3.3")
    assert verdicts(tmp_path, {"r.csv": csv}, body)[3] != "traced"


def test_a_clock_time_is_a_number_of_seconds(tmp_path):
    files = {"a/stats.json": '{"time": "0:15:33.4", "accuracy": 0.81}'}
    records = build_index(tree(tmp_path, files))[0]
    assert [round(r.value, 1) for r in records if r.column.endswith("time")] == [933.4]
    assert all("time" not in r.facets for r in records)


ENSEMBLE = "method,config,dataset,accuracy\n" + "".join(
    f"{m},{c},{d},{v}\n" for m, c, vals in [("mlp", "default", [.71, .72, .73]), ("mlp", "default_ensemble", [.81, .82, .83]),
                                             ("fcn", "default", [.61, .62, .63]), ("fcn", "default_ensemble", [.91, .92, .93])]
    for d, v in zip(["adiac", "beef", "coffee"], vals))


def cells(tmp_path, caption, row):
    body = ("\\begin{table}\n\\caption{%s}\n\\begin{tabular}{lrrr}\nMethod & adiac & beef & coffee \\\\\n%s \\\\\n"
            "\\end{tabular}\n\\end{table}") % (caption, row)
    return verdicts(tmp_path, {"r.csv": ENSEMBLE}, body)


def test_a_longer_version_the_text_names_is_left_open_not_called_wrong(tmp_path):
    got = cells(tmp_path, "Results for ensembles.", "MLP (default) & 81.0 & 82.0 & 83.0")
    assert got == ["ambiguous"] * 3


def test_a_longer_version_the_text_does_not_name_is_still_wrong(tmp_path):
    assert cells(tmp_path, "Results.", "MLP (default) & 81.0 & 82.0 & 83.0") == ["wrong context"] * 3


def test_the_odd_cell_of_a_row_that_checks_out_is_still_wrong(tmp_path):
    got = cells(tmp_path, "Results for ensembles.", "MLP (default) & 71.0 & 72.0 & 63.0")      # 63.0 is FCN's
    assert got == ["traced", "traced", "wrong context"]


def test_blank_lines_and_impossible_numbers_do_not_crash(tmp_path):
    body = "Our MLP reaches 0.81 accuracy on adiac, not 1e999 or 1e-999."
    got = verdicts(tmp_path, {"r.csv": "\n\nmethod,dataset,accuracy\nmlp,adiac,0.81\n"}, body)
    assert got[0] == "traced"
    assert [r.row for r in build_index(tmp_path / "res")[0]] == ["row 4"]


def test_a_stray_nul_byte_is_not_read_as_a_citation_marker():
    from citeplumb.cites.extract import _extract_tex

    assert _extract_tex("\\begin{document}\nSeen \x009999999999999999999999\x00 here.\n\\end{document}\n", "p.tex") == []


def test_another_methods_number_in_other_units_does_not_excuse_a_cell(tmp_path):
    csv = "method,dataset,rmse\n" + "".join(f"{m},house,{v}\n" for m, v in [("mlp", 7.1), ("fcn", 7.2), ("resnet", 7.3), ("encoder", 7.4)])
    csv += "".join(f"other,house,{v}\n" for v in [41230.0, 42310.0, 40120.0, 43140.0])      # only these fit, times 10^4
    body = ("\\begin{tabular}{lr}\nModel & house \\\\\nMLP & 4.123 \\\\\nFCN & 4.231 \\\\\nResNet & 4.012 \\\\\n"
            "Encoder & 3.201 \\\\\n\\end{tabular}")
    assert verdicts(tmp_path, {"r.csv": csv}, body) == ["not found"] * 4


def test_an_included_table_keeps_the_caption_written_around_it(tmp_path):
    res = tree(tmp_path, {"r.csv": ENSEMBLE})
    (tmp_path / "t.tex").write_text("\\begin{tabular}{lrrr}\nMethod & adiac & beef & coffee \\\\\n"
                                    "MLP (default) & 81.0 & 82.0 & 83.0 \\\\\n\\end{tabular}\n")
    (tmp_path / "p.tex").write_text("\\begin{document}\n\\begin{table}\n\\caption{Results for ensembles.}\n"
                                    "{\\small \\input{t}}\n\\end{table}\n\\end{document}\n")
    claims = check_numbers(tmp_path / "p.tex", res)[0]["claims"]
    assert [c["verdict"] for c in claims] == ["ambiguous"] * 3 and claims[0]["caption"] == "Results for ensembles."


def test_a_negated_score_is_the_positive_number_in_the_paper(tmp_path):
    csv = "method,dataset,score\nmlp,year,-7.42\nfcn,year,-9.1\n"
    assert verdicts(tmp_path, {"r.csv": csv}, "Our MLP reaches 7.42 on year.") == ["traced"]


def test_a_table_of_dataset_properties_is_not_checked_as_results(tmp_path):
    body = ("\\begin{table}\n\\caption{Properties of the datasets. Acc is accuracy.}\n\\begin{tabular}{lrr}\n"
            "{} & adiac & beef \\\\\nmajority class & 31 & 64 \\\\\n\\end{tabular}\n\\end{table}")
    assert verdicts(tmp_path, {"r.csv": ENSEMBLE}, body) == []


def test_a_row_printed_in_other_units_does_not_contradict_itself(tmp_path):
    csv = "method,dataset,accuracy\n" + "".join(f"mlp,{d},{v}\n" for d, v in
                                                 [("adiac", .71), ("beef", .72), ("coffee", .73), ("dodger", .74), ("house", -41620.0)])
    body = ("\\begin{tabular}{lrrrrr}\nMethod & adiac & beef & coffee & dodger & house \\\\\n"
            "MLP & 71.0 & 72.0 & 73.0 & 74.0 & 4.162 \\\\\n\\end{tabular}")
    assert verdicts(tmp_path, {"r.csv": csv}, body)[-1] != "wrong context"
