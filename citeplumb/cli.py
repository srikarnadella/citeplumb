"""Check the citations and the numbers in a paper draft.

Exit codes: 0 everything checked holds up, 1 something does not,
2 nothing flagged but something could not be settled, 3 bad input.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, check
from .cites.extract import MARKDOWN, TEX
from .cites.judge import ClaudeJudge
from .cites.sources import Fetcher
from .report import render_html, terminal

CACHE = str(Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "citeplumb")


def parser():
    p = argparse.ArgumentParser(
        prog="citeplumb", description="Check that cited sources support the sentences citing them, and trace result "
        "numbers to the files they came from.",
        epilog="Run `citeplumb` with no arguments to open the app in your browser. `citeplumb install` adds it to "
               "Claude Code; `citeplumb mcp` is the MCP server; `citeplumb aliases` suggests names for renamed runs.")
    p.add_argument("paper", help=".tex or .md file (\\input files are followed)")
    p.add_argument("--results", metavar="PATH", help="folder or file of CSV/TSV/JSON/JSONL/log results; checks the numbers")
    p.add_argument("--sources", metavar="DIR", help="folder of <citekey>.pdf/.txt/.md (or <citekey>.abstract.txt)")
    p.add_argument("--bib", action="append", default=[], help=".bib file (repeatable; default: all beside the paper)")
    p.add_argument("--aliases", metavar="FILE", help="JSON file of the names the paper uses for runs (default: "
                   "citeplumb-aliases.json beside the paper, if there is one)")
    p.add_argument("--runs", metavar="NAME", action="append", default=[], help="a results folder the paper reports, "
                   "such as tuned (repeatable): where it sits beside others, only it is read")
    p.add_argument("--only", choices=("citations", "numbers"), help="run one check even if the other is possible")
    p.add_argument("--no-fetch", action="store_true", help="never use the network for sources")
    p.add_argument("--cache-dir", default=CACHE, help=argparse.SUPPRESS)
    p.add_argument("--model", default="haiku", help="model passed to claude (default: haiku)")
    p.add_argument("--max-calls", type=int, default=20, help="cap on claude calls (default: 20)")
    p.add_argument("--claude-bin", default="claude", help="claude executable")
    p.add_argument("--timeout", type=int, default=180, help="seconds per claude call")
    p.add_argument("--dry-run", action="store_true", help="find citations and sources, but make no claude calls")
    p.add_argument("--all", action="store_true", help="also print what holds up")
    p.add_argument("--out", default="citeplumb-report", help="folder for report.html and report.json")
    p.add_argument("--version", action="version", version=__version__)
    return p


def _say(done, total, key, judging):
    if judging:
        print(f"checking citation {done}/{total}: {key}", file=sys.stderr)


def run(args, judge=None, fetcher=None):
    paper = Path(args.paper)
    if paper.suffix.lower() not in TEX + MARKDOWN:
        raise ValueError(f"unsupported input type: {paper.suffix or '(none)'} (use .tex or .md)")
    if not paper.is_file():
        raise ValueError(f"no such file: {paper}")
    if args.max_calls < 0:
        raise ValueError("--max-calls must be 0 or more")
    if args.sources and not Path(args.sources).is_dir():
        raise ValueError(f"--sources is not a folder: {args.sources}")
    if args.results and not Path(args.results).exists():
        raise ValueError(f"--results does not exist: {args.results}")
    if args.only == "numbers" and not args.results:
        raise ValueError("--only numbers needs --results")
    bib = [Path(b) for b in args.bib] or sorted(paper.resolve().parent.glob("*.bib"))
    cites = args.only == "citations" or (args.only is None and bool(bib or args.sources))
    numbers = args.only != "citations" and args.results
    if not cites and not numbers:
        raise ValueError("nothing to check against: give --results for the numbers, and --sources or a .bib file "
                         "for the citations")
    citations = section = None
    sources, not_run = {}, {}
    canned = False
    if cites:
        judge = judge or ClaudeJudge(args.claude_bin, args.model, args.timeout)
        if fetcher is None and not args.no_fetch:
            fetcher = Fetcher(args.cache_dir)
        citations, sources = check.check_citations(paper, bib, args.sources, fetcher, judge, args.max_calls,
                                                   args.dry_run, _say)
        canned = judge.canned
    else:
        not_run["citations"] = check.NOT_ASKED if args.only else check.NO_SOURCES
    if numbers:
        allow = check.result_filter(args.results, exclude=[args.sources])
        section, _, _ = check.check_numbers(paper, args.results, sources, allow, alias_file=args.aliases,
                                            runs=args.runs)
    else:
        not_run["numbers"] = check.NOT_ASKED if args.only else check.NO_RESULTS
    return check.combine(paper.name, citations, section, not_run, canned)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] == "web":       # no arguments: open the app in the browser
        from .web import main as web_main
        return web_main(argv[1:])
    if argv[0] == "mcp":                   # MCP server on stdin/stdout, for AI agents
        from .mcptools import main as mcp_main
        return mcp_main(argv[1:])
    if argv[0] == "aliases":               # suggest names for runs, to be confirmed one by one
        from .aliases import main as aliases_main
        return aliases_main(argv[1:])
    if argv[0] in ("install", "uninstall"):
        from .install import main as install_main
        return install_main(argv[0], argv[1:])
    args = parser().parse_args(argv)
    # a relative path to the executable must survive the judge's change of directory
    if os.sep in args.claude_bin:
        args.claude_bin = os.path.abspath(args.claude_bin)
    try:
        report = run(args)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "report.html").write_text(render_html(report), encoding="utf-8")
    except (OSError, ValueError) as e:
        print(f"citeplumb: {e}", file=sys.stderr)
        return 3
    print(terminal(report, args.all))
    print(f"\nReports: {out / 'report.html'}  {out / 'report.json'}")
    return check.EXIT[report["status"]]
