"""Results as experiment code writes them: one folder per seed, splits as JSON keys, count columns."""
import json

from citeplumb.check import check_numbers


def seeds(tmp_path, model="mlp", test=(0.80, 0.82, 0.84), val=(0.90, 0.92, 0.94), dataset="adult"):
    for n, (t, v) in enumerate(zip(test, val)):
        folder = tmp_path / "res" / dataset / model / "tuned" / str(n)
        folder.mkdir(parents=True)
        (folder / "stats.json").write_text(json.dumps({
            "dataset": dataset, "algorithm": model, "time": f"00:0{n}:11",
            "metrics": {"val": {"accuracy": v}, "test": {"accuracy": t}}}))


def verdicts(tmp_path, text):
    (tmp_path / "p.md").write_text(text)
    section, _, _ = check_numbers(tmp_path / "p.md", tmp_path / "res")
    return [c["verdict"] for c in section["claims"]]


def test_mean_over_numbered_run_folders_is_traced(tmp_path):
    seeds(tmp_path)
    assert verdicts(tmp_path, "The test accuracy of mlp on adult is 82.0%.") == ["traced"]


def test_one_run_folder_is_not_the_result(tmp_path):
    seeds(tmp_path)
    assert verdicts(tmp_path, "The test accuracy of mlp on adult is 84.0%.") != ["traced"]


def test_nested_split_key_is_a_split(tmp_path):
    seeds(tmp_path)
    assert verdicts(tmp_path, "The test accuracy of mlp on adult is 92.0%.") == ["wrong context"]


def test_numbered_folders_that_stand_alone_are_not_averaged(tmp_path):
    for year, value in (("2023", 0.5), ("2024", 0.7)):
        (tmp_path / "res" / year).mkdir(parents=True)
        (tmp_path / "res" / year / "eval.csv").write_text(f"method,accuracy\nmlp,{value}\n")
    assert verdicts(tmp_path, "The accuracy of mlp is 60.0%.") != ["traced"]


def test_a_count_column_is_not_a_metric(tmp_path):
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "r.csv").write_text("method,dataset,split,accuracy,seeds\nmlp,adult,test,0.82,15\nsnn,adult,test,0.79,15\n")
    (tmp_path / "p.tex").write_text("\\begin{table}\n\\caption{Test results over 15 random seeds.}\n\\begin{tabular}{lc}\n"
                                    "Method & adult \\\\\nmlp & 0.820 \\\\\n\\end{tabular}\n\\end{table}\n")
    section, _, _ = check_numbers(tmp_path / "p.tex", tmp_path / "res")
    assert [c["verdict"] for c in section["claims"]] == ["traced"]


def test_a_mean_stands_for_the_runs_it_was_taken_from(tmp_path):
    seeds(tmp_path, test=(0.8201, 0.8199, 0.8200))
    assert verdicts(tmp_path, "The test accuracy of mlp on adult is 82.0%.") == ["traced"]


def test_a_dataset_written_as_a_path_is_known_by_its_name(tmp_path):
    (tmp_path / "res").mkdir()
    for name, value in (("adult", 0.82), ("helena", 0.38)):
        (tmp_path / "res" / f"{name}.json").write_text(json.dumps(
            {"dataset": f"data/{name}", "algorithm": "mlp", "accuracy": value}))
    assert verdicts(tmp_path, "The accuracy of mlp on adult is 82.0%.") == ["traced"]
    assert verdicts(tmp_path, "The accuracy of mlp on helena is 82.0%.") == ["wrong context"]


def test_a_setting_the_text_never_names_leaves_the_match_open(tmp_path):
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "r.csv").write_text("method,config,accuracy\nmlp,single,0.82\nmlp,ensemble,0.85\n")
    assert verdicts(tmp_path, "The accuracy of mlp is 82.0%.") == ["ambiguous"]
    assert verdicts(tmp_path, "The single accuracy of mlp is 82.0%.") == ["traced"]


def warned(tmp_path, csv_text, sentence):
    (tmp_path / "res").mkdir(exist_ok=True)
    (tmp_path / "res" / "r.csv").write_text(csv_text)
    paper = tmp_path / "p.tex"
    paper.write_text("\\begin{document}\n" + sentence.replace("%", "\\%") + "\n\\end{document}\n")
    return [w for w in check_numbers(paper, tmp_path / "res")[0]["warnings"] if "more than one version" in w]


TWO = "method,config,accuracy\nmlp,single,0.82\nmlp,ensemble,0.85\n"


def test_results_mixing_versions_the_paper_never_names_are_warned_about(tmp_path):
    got = warned(tmp_path, TWO, "The accuracy of mlp is 82.0%.")
    assert got and "ensemble" in got[0] and "single" in got[0]


def test_no_warning_when_the_text_names_the_version_or_there_is_only_one(tmp_path):
    assert not warned(tmp_path, TWO, "The single accuracy of mlp is 82.0%.")
    assert not warned(tmp_path, TWO.replace("mlp,ensemble,0.85\n", ""), "The accuracy of mlp is 91.0%.")
    assert not warned(tmp_path, "method,accuracy\nmlp,0.82\nresnet,0.85\n", "Our accuracy is 82.0%.")


def test_per_class_scores_are_not_taken_for_versions(tmp_path):
    rows = "method,class,accuracy\nmlp,0,0.82\nmlp,1,0.85\nmlp,macro avg,0.83\n"
    assert not warned(tmp_path, rows, "The accuracy of mlp is 91.0%.")


def results_tree(tmp_path, files):
    for name, content in files.items():
        (tmp_path / "res" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "res" / name).write_text(json.dumps(content))


def test_part_of_a_method_name_is_not_read_as_a_metric(tmp_path):
    results_tree(tmp_path, {"mlp-lr/california/report.json": {"test": {"rmse": 0.45}},
                            "mlp-lr/california/tuning.json": {"config": {"lr": 0.001}},
                            "mlp/california/report.json": {"test": {"rmse": 0.52}}})
    assert verdicts(tmp_path, "On california, MLP-LR reaches 0.450 on the test set.") == ["traced"]


def test_a_known_metric_inside_a_longer_name_still_counts(tmp_path):
    results_tree(tmp_path, {"test_accuracy/mlp.json": {"accuracy": 0.82, "f1": 0.7}})
    assert verdicts(tmp_path, "The test accuracy of mlp is 82.0%.") == ["traced"]


def test_a_name_used_at_two_folder_depths_does_not_reject_the_run_it_names(tmp_path):
    acc = lambda v: {"test": {"accuracy": v}}
    results_tree(tmp_path, {"catboost/gesture/report.json": acc(0.692), "mlp/gesture/report.json": acc(0.601),
                            "stack/gesture/catboost/report.json": acc(0.75)})
    assert verdicts(tmp_path, "The test accuracy of catboost on gesture is 69.2%.") == ["traced"]


def test_a_repeated_name_never_confirms_a_number_from_an_unnamed_version(tmp_path):
    acc = lambda v: {"test": {"accuracy": v}}
    results_tree(tmp_path, {"catboost/gesture/single/report.json": acc(0.692),
                            "catboost/gesture/ensemble/report.json": acc(0.731),
                            "mlp/gesture/single/report.json": acc(0.601),
                            "stack/gesture/ensemble/catboost/report.json": acc(0.75)})
    assert verdicts(tmp_path, "The test accuracy of catboost on gesture is 69.2%.") == ["ambiguous"]


def test_an_alias_for_the_reported_version_settles_it_and_the_warning_goes(tmp_path):
    acc = lambda v: {"test": {"accuracy": v}}
    results_tree(tmp_path, {"mlp/single/report.json": acc(0.82), "mlp/ensemble_5/report.json": acc(0.85),
                            "resnet/single/report.json": acc(0.80), "resnet/ensemble_5/report.json": acc(0.87)})
    (tmp_path / "citeplumb-aliases.json").write_text('{"ensemble_5": ["ensembles"]}')
    paper = tmp_path / "p.tex"
    paper.write_text("\\begin{document}\nWith ensembles, the test accuracy of mlp is 85.0\\%.\n\\end{document}\n")
    section = check_numbers(paper, tmp_path / "res")[0]
    assert [c["verdict"] for c in section["claims"]] == ["traced"]
    assert not [w for w in section["warnings"] if "more than one version" in w]


def test_folders_named_by_seed_ranges_are_repeats(tmp_path):
    from citeplumb.nums.index import build_index

    def means(names):
        root = tmp_path / "-".join(names)
        for name, value in zip(names, [0.81, 0.82, 0.86]):
            (root / "mlp" / name).mkdir(parents=True)
            (root / "mlp" / name / "stats.json").write_text('{"accuracy": %s}' % value)
        return [round(r.value, 2) for r in build_index(root)[0] if r.derived.startswith("mean")]

    assert means(["0_4", "5_9", "10_14"]) == [0.83]
    assert means(["1_2", "1_3", "2_3"]) == []          # these overlap: settings, not repeats
