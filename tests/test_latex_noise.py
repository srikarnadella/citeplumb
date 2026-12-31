import pytest

from citeplumb.nums.extract import extract


def table(head, *rows, caption="Results."):
    body = " \\\\\n".join([head, *rows])
    return (f"\\begin{{table}}\\caption{{{caption}}}\n\\begin{{tabular}}{{lll}}\n{body} \\\\\n\\end{{tabular}}\\end{{table}}")


def numbers(tex):
    claims, skipped = extract(tex, True)
    return [c.num.raw for c in claims], skipped


def test_setting_columns_are_skipped_and_counted():
    head = r"Model & $N$ & $d_{\text{ff}}$ & \#H & Batch Size & \# Epochs & Beam size & BLEU"
    assert numbers(table(head, r"base & 6 & 2048 & 768 & 32 & 10 & 4 & 25.8")) == (["25.8"], ["6", "2048", "768", "32", "10", "4"])


@pytest.mark.parametrize("head", [
    "Error", "R", "P", "F1", r"\# Params", r"\# Errors", "Accuracy at batch size", "Epoch time", "Layer accuracy", "CIFAR-10", "Loss",
])
def test_result_columns_are_never_skipped(head):
    assert numbers(table(f"Model & {head}", "ours & 84.2")) == (["84.2"], [])


def test_setting_rows():
    rows = ("Batch Size & 32 & 64", r"\# Epochs & 30 & 25", "Dropout & 0.1 & 0.2")
    assert numbers(table("Setting & MNLI & QNLI", *rows, caption="The hyperparameters we used."))[0] == []
    # in a table of results, a row called Dropout is a method
    assert numbers(table("Method & MNLI & QNLI", "Dropout & 84.1 & 84.2"))[0] == ["84.1", "84.2"]
    assert numbers(table("Setting & Accuracy", "Batch size & 84.1"))[0] == ["84.1"]


@pytest.mark.parametrize("cell,label", [
    (r"\rule{0pt}{2.0ex}base", "base"),
    (r"\specialrule{1pt}{-1pt}{0pt} base", "base"),
    (r"{\bf Large} model", "Large model"),
    (r"{\small base}", "base"),
    (r"BERT$_{\small \textsc{Base}}$", "BERT _Base"),
    (r"Adapter$^{\text{L}}$ (0.37M)", "Adapter L (0.37M)"),
    (r"\textbf{\underline{ours}}$^\dagger$", "ours"),
    (r"\quad R\&D \textcolor{red}{x}", "R&D x"),
    (r"\multicolumn{1}{l}{\textbf{ours}}", "ours"),
])
def test_markup_stays_out_of_labels(cell, label):
    claim, = extract(table(r"Model & {\bf F1}", rf"{cell} & \textbf{{\underline{{84.2}}}}"), True)[0]
    assert claim.scopes[0][0] == f"{label} | F1"


@pytest.mark.parametrize("text", [
    "We chose the best learning rate (among 8e-4, 6e-4, 4e-4, and 1e-4) on the dev set.",
    "The rate is $lr = m^{-0.25} \\cdot \\max({iter}^{-0.75}, {ramp}^{-1.25})$.",
    r"We used Adam with $\beta_1=0.8$, $\beta_2=0.95$ and $\epsilon=10^{-7}$, and $P_{drop}=0.3$.",
    "\\begin{tikzpicture}\\addplot coordinates { (30, 78.6) (50, 79.6) };\\end{tikzpicture}",
    "\\begin{comment}\nAccuracy was 11.1\\%.\n\\end{comment}",
])
def test_settings_and_formulas_in_prose_are_not_results(text):
    assert numbers(text)[0] == []


@pytest.mark.parametrize("text,expected", [
    (r"With a learning rate of 0.1 and 0.842 F1 on the test set.", ["0.842"]),
    (r"With dropout, accuracy rises to 84.2\%.", ["84.2%"]),
    (r"With a dropout of 0.1, 84.2\% accuracy.", ["84.2%"]),
    (r"The test accuracy $acc_{test} = 84.2$ is high.", ["84.2"]),
    (r"We get $F_1 = 0.842$.", ["0.842"]),
])
def test_results_near_settings_are_kept(text, expected):
    assert numbers(text)[0] == expected


def test_subscript_spreads_do_not_hide_the_value():
    claims, _ = extract(table(r"Model & BLEU & MET", r"Adapter & 49.8\textsubscript{$\pm$.1} & .41"), True)
    assert [(c.num.raw, c.std, c.scopes[0][0]) for c in claims] == [
        ("49.8", False, "Adapter | BLEU"), (".1", True, "Adapter | BLEU"), (".41", False, "Adapter | MET")]


def test_greek_setting_columns():
    assert numbers(table(r"Model & $\epsilon_{ls}$ & BLEU", "base & 0.1 & 25.8"))[0] == ["25.8"]


@pytest.mark.parametrize("text,expected", [
    (r"With dropout, 84.2\% accuracy on CIFAR-10.", ["84.2%"]),
    (r"After 10 epochs, 84.2\% accuracy is reached.", ["84.2%"]),
    (r"We get, with a higher learning rate, 83.1\% accuracy.", ["83.1%"]),
    (r"With dropout, 0.842 F1 is reached.", ["0.842"]),
    (r"With dropout, 0.842 is reached on SVHN.", ["0.842"]),
])
def test_a_result_after_a_setting_and_a_comma_is_kept(text, expected):
    assert numbers(text)[0] == expected


def test_ablation_variants_named_after_a_setting_are_results():
    assert numbers(table("Method & CIFAR-10 & SVHN", "+ larger batch size & 84.1 & 91.2"))[0] == ["84.1", "91.2"]
    assert numbers(table("Data & ours & + larger batch size", "SVHN & 84.1 & 91.2"))[0] == ["84.1", "91.2"]


def test_correlation_and_effect_size_columns_are_results():
    assert numbers(table("Model & r & d", "ours & 0.84 & 0.31"))[0] == ["0.84", "0.31"]
    assert numbers(table("Model & r & BLEU", "ours & 8 & 0.31", caption="LoRA hyperparameters."))[0] == ["0.31"]


def test_font_commands_alone_on_a_line_keep_line_numbers():
    from citeplumb.nums.extract import extract
    claims, _ = extract("\\small\n\\bfseries\n\nOur model reaches 84.2\\% accuracy.\n", True)
    assert [c.line for c in claims] == [4]


def test_tables_that_describe_data_or_settings_are_not_results():
    from citeplumb.nums.extract import extract

    def numbers(header, row, caption):
        tex = ("\\begin{document}\n\\begin{table}\n\\caption{%s}\n\\begin{tabular}{lrrr}\n%s \\\\\n%s \\\\\n"
               "\\end{tabular}\n\\end{table}\n\\end{document}\n") % (caption, header, row)
        return [c.num.raw for c in extract(tex, True)[0]]

    assert numbers("Dataset & Old length & Classes & Train", "Digits & 93 & 10 & 6600", "The archive.") == []
    assert numbers("Dataset & Train size & Test size & No. Classes", "Chinatown & 2403 & 1184 & 30", "New data.") == []
    assert numbers("Method & Depth & Batch & Decay", "MLP & 3 & 16 & 0.9", "Optimization's hyperparameters.") == []
    assert numbers("Method & Train & Test & F1", "MLP & 98.1 & 84.2 & 83.0", "Results.") == ["98.1", "84.2", "83.0"]


def test_results_tables_survive_the_skip_rules():
    from citeplumb.nums.extract import extract

    def numbers(header, row, caption):
        tex = ("\\begin{document}\n\\begin{table}\n\\caption{%s}\n\\begin{tabular}{lrrrr}\n%s \\\\\n%s \\\\\n"
               "\\end{tabular}\n\\end{table}\n\\end{document}\n") % (caption, header, row)
        return [c.num.raw for c in extract(tex, True)[0]]

    assert numbers("Method & Adiac & Beef", "FCN & 86.1 & 67.3",
                   "Test accuracy with tuned hyperparameters.") == ["86.1", "67.3"]
    assert numbers("Dataset & Train size & Test size & MLP & FCN & ResNet", "Adiac & 410 & 412 & 38.2 & 86.1 & 81.5",
                   "Comparison.") == ["38.2", "86.1", "81.5"]


def test_counts_of_data_are_not_results_whichever_way_the_table_runs():
    from citeplumb.nums.extract import extract

    def numbers(header, *rows):
        tex = ("\\begin{document}\n\\begin{tabular}{lrrr}\n" + header + " \\\\\n" + "".join(r + " \\\\\n" for r in rows)
               + "\\end{tabular}\n\\end{document}\n")
        return [c.num.raw for c in extract(tex, True)[0]]

    assert numbers("Name & \\# Train & \\# Validation & \\# Test", "Rivers & 5200 & 1300 & 1700") == []
    assert numbers("{} & GE & CH", "\\#objects & 5120 & 8000", "\\#num. features & 24 & 12") == []
    assert numbers("Model & \\# trees & Test acc", "XGB & 2000 & 87.1") == ["2000", "87.1"]


def test_a_long_run_of_digits_does_not_freeze_the_check():
    import time

    from citeplumb.nums.extract import extract

    start = time.time()
    claims = extract("\\begin{document}\nrun " + "1" * 24 + "x reaches 84.2 accuracy\n\\end{document}\n", True)[0]
    assert claims[-1].num.raw == "84.2" and time.time() - start < 0.5
