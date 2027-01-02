# Citeplumb

Two questions to ask of a paper before anyone else does:

- Does each cited source support the sentence that cites it?
- Which file, row and column did each result number come from?

Give citeplumb a `.tex` or Markdown paper, the sources it cites and your results files. You get one report, with what
needs another look first. It runs on your own computer, from the command line, as a local page in your browser, or
inside an AI agent.

Project page: <https://srikarnadella.github.io/citeplumb/>

It is early. It can confirm a wrong number, and some layouts of results folders leave right ones unsettled. See
[Results](#results) and [Known limits](#known-limits).

![Results for the bundled example, whose papers, results and errors are invented](docs/results.png)

## How it works

- **Citations** are judged by a model from the source text. It must quote the passage it relies on, and citeplumb checks
  that the quote is really there. A "supported" without a real quote becomes "couldn't check".
- **Numbers** are matched by rule, with no model and no network. Rounding, percent against fraction, differences,
  relative change, ratios and mean or std over seeds are understood. "Wrong context" means the value exists but belongs
  to another run, dataset, split or metric.

| | Needs a look | You decide | Holds up |
|---|---|---|---|
| Citations | not supported, partly supported | couldn't check | supported |
| Numbers | wrong context, not found | ambiguous | traced |

One number from the bundled example, whose paper and results are invented:

<!-- example:start -->
```text
paper.tex:  Our method achieves a test accuracy of 85.2% on CIFAR-10.
train.log:  model=ours dataset=CIFAR-10 epoch=90 train_loss=0.2143 val_accuracy=0.8519
verdict:    wrong context. value exists, but not for split=test
```
<!-- example:end -->

## Results

"Errors let through" means a wrong item that came back as supported or traced.

<!-- results:start -->
| Test | Errors flagged | Errors let through | Correct items flagged | Correct items confirmed | Run |
| --- | --- | --- | --- | --- | --- |
| Citations: model reads the abstract | 69 of 73 | 1 of 73 | 11 of 24 | 13 of 24 | 2026-12-22, earlier version |
| For comparison, model answering from memory | 48 of 73 | 0 of 73 | 9 of 24 | 10 of 24 | 2026-12-23, earlier version |
| Numbers, synthetic drafts in held-back wording | 93.3% of 1985 | 0.1% of 1985 | 0.0% of 2015 | 88.3% of 2015 | 2026-12-31 |
| Numbers, two real papers: one CSV with every setting | 114 of 131 | 0 of 131 | 0 of 131 | 44 of 131 | 2027-01-01, current version |
| Numbers, two real papers: run folders, reported runs only | 103 of 131 | 0 of 131 | 0 of 131 | 113 of 131 | 2027-01-01, current version |
| Numbers, two real papers: run folders, everything | 80 of 131 | 0 of 131 | 0 of 131 | 11 of 131 | 2027-01-01, current version |
| Numbers, two real papers: run folders, reported version ticked | 84 of 131 | 0 of 131 | 0 of 131 | 113 of 131 | 2027-01-01, current version |
| Numbers, two real papers: for comparison, searching the results for the value | 27 of 131 | 104 of 131 | 0 of 131 | 131 of 131 | 2027-01-01, current version |
| Numbers, two real papers: for comparison, Claude Sonnet given the table and one CSV | 131 of 131 | 0 of 131 | 0 of 131 | 131 of 131 | 2026-12-23, earlier version |
<!-- results:end -->

Note, 2027-01-02: the rows marked "earlier version" (2026-12-22 and 2026-12-23) come from an earlier run and have not been
rerun. The synthetic-drafts row was run on 2026-12-31.

Read these with care:

- The real papers are two from one research group. The errors were planted by us, not the authors'. Both papers were
  also used to fix the tool, so these are not held-out scores.
- For the real-paper rows, the test script supplies one results table or folder per paper, a list of the names the paper
  uses, and its own short caption for each table naming the metric and test set. It leaves out the 20 of 282 table cells
  it could not reproduce from the raw files.
- "Searching the results" looks for each value among seed averages the script computed, so it confirms every correct
  number by construction. "Reported version ticked" means naming the results folder the paper reports, in the app or
  with `--runs`.
- **Claude did better on this test.** Given the same table and tidy CSV, and told which setting to use, Sonnet got
  every cell right and Haiku let one error through in six runs (earlier version, not rerun). Claude Code with file access
  was not tried. Use Citeplumb when you want the cell behind each number, no model, or your run folders read for you.
- The synthetic drafts and their checker were written by the same author. The 88.3% combines table cells (all confirmed)
  and prose (71.3% confirmed).
- The citation rows use claims from [SciFact](https://github.com/allenai/scifact) against abstracts, run with `haiku` on
  an earlier version of the code and not rerun. The 25 overstated claims among them were written by hand
  (`eval/partly.jsonl`). One half of the set was used to tune the prompt, and the rows pool both halves.
- That run gave the model each abstract as if it were the full text. In normal use, a "not supported" from an abstract
  alone becomes "couldn't check".
- Errors neither flagged nor let through came back unsettled ("couldn't check" or "ambiguous"). Reading the abstract
  flagged 69 of 73 citation errors against 48 from memory, though it let 1 through and memory none.

<!-- whole:start -->
On the two whole papers, with the raw results folders and no names file, the check marked 219 of 260 numbers as traced on one and 470 of 589 on the other. There is no answer key for these, so this shows coverage, not accuracy. It marked 5 on the first and 23 on the second as wrong context or not found. Numbers it skips, such as years and settings, are not in these totals.
<!-- whole:end -->

The saved output is in `eval/results/`. Rebuild the table with `uv run python -m scripts.results_table --write`.

## Known limits

<!-- leaks:start -->
Planted errors can still be confirmed. On the two whole papers, 0 of 289 changed values, 0 of 366 numbers under swapped column headings and 58 of 655 numbers under swapped row labels still came back as traced. Changed values were drawn only from table numbers the check had already traced, and swapped lines whose cells could not be matched are not counted.
<!-- leaks:end -->

One known case is a failing test marked as expected (`tests/test_align.py`): rows whose labels are swapped can still be
traced when the results folders name the variants differently from the paper.

- **It is not proof.** Models can be wrong both ways, a verified quote only shows that the words are in the source,
  and "traced" only means consistent with that cell. Use the report to decide what to reread.
- A source written to mislead the judge could still sway a verdict. Source text is marked as untrusted. From the
  command line and the app the judge has no tools; inside an AI agent, your agent is the judge and keeps its own.
- No paywalled papers and no scanned PDFs. Figures, tables and equations in sources often extract badly. Long sources
  (over 40,000 characters) are judged on excerpts.
- It does not check that a reference is real or its details correct.
- Numbers are matched by name, not meaning: a run called `exp_017` that the paper calls "the large model" needs an alias.
  Most small whole numbers, years and settings (batch size, learning rate, layers) are skipped, so errors there go unseen; the report says how many.
- No figures or notebooks, no macros with arguments or from `.sty` files, and complex tables may be misread. A macro defined
  in two different ways is not filled in; the report warns about it. An invented number can still match a real one by
  coincidence.
- It cannot tell whether your results files are right.

## How to run

```sh
git clone https://github.com/srikarnadella/citeplumb
cd citeplumb
uv run citeplumb                 # opens the local page; press "Try the example"
uv run pytest                    # no network, no model calls
```

**On a Mac:** double-click `Start citeplumb.command`. It opens in your browser. Press **Try the example**, or drop in
your files. If macOS blocks the file because it was downloaded, try to open it once, then go to
System Settings > Privacy & Security and choose **Open Anyway**.

**From a terminal:** `uv run citeplumb` in the folder, or `pipx install .` and then `citeplumb`.

You need [uv](https://docs.astral.sh/uv/) or Python 3.10+. Checking citations also needs
[Claude Code](https://claude.ai/download), signed in. Checking numbers needs nothing else, and neither does the example.

Either check works alone: add only results to check numbers, or only sources or a `.bib` to check citations. The
report says which check did not run.

### Command line

    citeplumb paper.tex --sources pdfs/ --results results/
    citeplumb paper.tex --results results/ --only numbers

It follows `\input` and `\include`, fills in macros without arguments (`\newcommand{\acc}{84.2}`), and uses every `.bib` beside the paper unless you name one with `--bib`. It writes
`citeplumb-report/report.html` and `report.json`. Exit codes: `0` everything checked holds up, `1` something does not,
`2` nothing flagged but something could not be settled, `3` bad input.

Sources are `<citekey>.pdf`, `.txt`, `.md` or `<citekey>.abstract.txt`. Missing ones are looked for on arXiv and a short
list of open-access hosts, unless you pass `--no-fetch`. `--dry-run` makes no model calls.

Results are CSV, TSV, JSON, JSONL and `key=value` logs. File and folder names count as labels (`ours/run1.csv`).
Numbered sibling folders (`mlp/0/`, `mlp/1/`) are read as repeat runs and averaged. **Point `--results` at only the runs
your paper reports:** with default, tuned and ensemble runs mixed together, numbers come back ambiguous.

**Renamed runs:** if the paper says "the large model" and the results say `exp_017`, put that in
`citeplumb-aliases.json` beside the paper, or name another file with `--aliases`:

    {"exp_017": ["the large model", "our large model"]}

In the app, add that file in the same box as the paper. The report lists the aliases it used. A wrong one can make a wrong number look traced, so add only what you know.
`citeplumb aliases paper.tex --results results/` asks `claude` for suggestions and saves the ones you say yes to.

**Cost and privacy:** one `claude` call per citing sentence and source, at most 20 unless you change `--max-calls`, on
your own Claude account, with `haiku` by default. Your citing sentences and the source text (excerpts, if long) are sent to the
model. The numbers check calls no model and sends nothing. `citeplumb aliases`, which
only runs when you type it, sends run, method and dataset names from your results and short phrases and table row names
from your paper. It leaves out values and whole sentences, shows you the names and asks before sending. The model only
suggests names; you confirm them, and the verdicts still come from the rules.

### From your AI agent

**As a Claude Code plugin** (needs [uv](https://docs.astral.sh/uv/)):

    /plugin marketplace add srikarnadella/citeplumb
    /plugin install citeplumb@citeplumb

From a local copy, `claude --plugin-dir path/to/this/folder` loads it for one session.

**Or register it yourself:**

    citeplumb install        # or: uv run citeplumb install

This adds an MCP server and a skill to Claude Code. It lists both changes and asks first; `citeplumb uninstall` removes
them. Restart Claude Code, then ask, for example, "check the citations and numbers in paper.tex". The agent you are
talking to judges the citations itself, so there are no nested `claude` calls. If you installed with `uv run`, keep this
folder where it is.

Tools: `check_citations`, `list_claims`, `get_passages`, `submit_verdict`, `check_numbers`, `find_value`,
`write_report`. The server reads and writes its reports only under the project folder and downloads nothing unless asked to;
downloaded sources are cached in `~/.cache/citeplumb`.

<details>
<summary>Other clients</summary>

Use the full path from `which citeplumb`, and name the one folder it may use.

**Claude Desktop** (`claude_desktop_config.json`) and most others:

```json
{"mcpServers": {"citeplumb": {"command": "/full/path/to/citeplumb",
                              "args": ["mcp", "--root", "/full/path/to/your/paper"]}}}
```

**Cursor** (`.cursor/mcp.json`):

```json
{"mcpServers": {"citeplumb": {"type": "stdio", "command": "citeplumb",
                              "args": ["mcp", "--root", "${workspaceFolder}"]}}}
```

**Claude Code, by hand:** `claude mcp add --scope user citeplumb -- citeplumb mcp`

</details>

## Safety of the local app

It listens only on 127.0.0.1, refuses requests from other web pages (Host, Origin and a per-launch token), loads
nothing from the internet into the page (checking may download sources your bibliography links to), and keeps your files in a temporary folder that is removed when you quit. Up to 40 MB per check.

## Related work by me

[Claimed vs. Done](https://github.com/srikarnadella/claimed-vs-done-read-coverage) asks a related question about AI
agents: did the agent read the files it says it reviewed?

## License

[MIT](LICENSE). The bundled fonts, Schibsted Grotesk and Martian Mono, are under the SIL Open Font License 1.1
(`citeplumb/ui/fonts/`). The project page also uses KaTeX's fonts (MIT, `docs/assets/fonts/`). Its engraved hand was drawn
by a program from a CC0 MakeHuman model.

`eval/partly.jsonl` is not under the MIT license: its claims are adapted from [SciFact](https://github.com/allenai/scifact)
and stay under SciFact's CC BY-NC license.
