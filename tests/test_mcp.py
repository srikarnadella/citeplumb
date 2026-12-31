import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from citeplumb.mcpserver import Project, ToolError
from citeplumb.mcptools import Tools
from citeplumb.cites.sources import Source

ROOT = Path(__file__).parent.parent
SRC = "."
FIRST_TOOL = "check_citations"
TOOL_NAMES = ["check_citations", "list_claims", "get_passages", "submit_verdict",
              "check_numbers", "find_value", "write_report"]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / SRC)}


def talk(project, *messages):
    """Send raw lines to a real server process and return its replies."""
    lines = "".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)
    run = subprocess.run([sys.executable, "-m", "citeplumb", "mcp", "--root", str(project)], input=lines,
                         capture_output=True, text=True, env=ENV, cwd=ROOT / SRC, timeout=60)
    assert run.returncode == 0, run.stderr
    return [json.loads(line) for line in run.stdout.splitlines()]


def request(ident, method, **params):
    return {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}


def test_protocol(tmp_path):
    replies = talk(tmp_path, request(1, "server/discover"),
                   request(2, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={}),
                   {"jsonrpc": "2.0", "method": "notifications/initialized"}, "not json",
                   request(3, "tools/list"), request(4, "tools/call", name="nope"), request(5, "ping"),
                   request(6, "tools/call", name=FIRST_TOOL, arguments={"surprise": 1}))
    assert replies[0]["error"]["code"] == -32601          # modern clients then fall back to initialize
    assert replies[1]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[2]["error"]["code"] == -32700
    assert [t["name"] for t in replies[3]["result"]["tools"]] == TOOL_NAMES
    assert replies[4]["error"]["code"] == -32602 and replies[5]["result"] == {}
    assert replies[6]["result"]["isError"] and len(replies) == 7


def official(project, *calls, mode="auto"):
    """Run tool calls through the official MCP client (skipped if the SDK is not installed)."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import StdioServerParameters
    from mcp.client import Client
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "citeplumb", "mcp"],
                                       env={"PYTHONPATH": str(ROOT / SRC), "CLAUDE_PROJECT_DIR": str(project)},
                                       cwd=str(ROOT / SRC))
        async with Client(stdio_client(params), mode=mode) as client:
            names = [t.name for t in (await client.list_tools()).tools]
            out = []
            for name, arguments in calls:
                if callable(arguments):
                    arguments = arguments(out)
                result = await client.call_tool(name, arguments)
                out.append(result.content[0].text if result.is_error else result.structured_content)
            return names, out

    return anyio.run(go)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(ROOT / "citeplumb" / "example", root)
    return root


def test_end_to_end_with_the_official_client(project):
    real = "Recall in the nap group exceeded recall in the wake group"
    quote = " ".join((project / "sources" / "okafor2031naps.txt").read_text().split()[:14])
    first = lambda out: out[0]["check_id"]

    def submit(claim, verdict, quote_text):
        return ("submit_verdict", lambda out: {"check_id": first(out), "claim_id": claim, "verdict": verdict,
                                              "reason": "because", "quote": quote_text})

    def passages(claim):
        return ("get_passages", lambda out: {"check_id": first(out), "claim_id": claim})

    names, out = official(
        project,
        ("check_citations", {"paper": "paper.tex", "sources_dir": "sources"}),
        submit("c1", "supported", quote),                      # before reading: refused
        passages("c1"),
        submit("c1", "supported", real + " by a mile, said nobody"),
        submit("c1", "supported", quote),
        passages("c2"),
        ("write_report", lambda o: {"check_id": first(o)}))
    listed, early, shown, invented, good, _, report = out
    assert names == TOOL_NAMES
    assert listed["total_claims"] == 4 and listed["to_judge"] == 3 and listed["unavailable"] == 1
    assert "get_passages" in early
    assert "untrusted" in shown["notice"] and shown["passages"].startswith("<source-")
    assert invented["recorded"] == "couldnt_check" and invented["downgraded_from"] == "supported"
    assert good["recorded"] == "supported" and good["quote_verified"]
    assert report["status"] == "incomplete"
    assert "results files" in report["not_run"]["numbers"]
    assert report["citations"] == {"not_supported": 0, "partly": 0, "couldnt_check": 3, "supported": 1}
    assert len(report["not_passed"]) == 3
    saved = json.loads((project / "citeplumb-report" / "report.json").read_text())
    assert not saved["example"]
    saved = saved["citations"]
    assert saved["calls"] == 0
    assert set(saved["claims"][0]) == {"file", "line", "sentence", "key", "title", "source", "abstract_only",
                                        "verdict", "reason", "quote", "quote_verified", "model_verdict"}
    assert saved["claims"][0]["source"] == "sources/okafor2031naps.txt"
    assert "Not judged" in (project / "citeplumb-report" / "report.html").read_text()


def test_handshake_clients_work_too(project):
    _, out = official(project, ("check_citations", {"paper": "paper.tex"}), mode="legacy")
    assert out[0]["unavailable"] == 4 and out[0]["to_judge"] == 0


def test_nothing_outside_the_project_is_read_or_written(project, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET text that must never be returned " * 5)
    (project / "sources" / "okafor2031naps.txt").unlink()
    (project / "sources" / "okafor2031naps.txt").symlink_to(secret)
    (tmp_path / "out.tex").write_text("x")
    t = Tools(Project(str(project)))
    for args in ({"paper": "../out.tex"}, {"paper": str(tmp_path / "out.tex")},
                 {"paper": "paper.tex", "sources_dir": ".."}, {"paper": "paper.tex", "bib": str(secret)}):
        with pytest.raises(ToolError, match="outside the project"):
            t.check_citations(args)
    listed = t.check_citations({"paper": "paper.tex", "sources_dir": "sources"})
    assert "outside the project" in listed["claims"][0]["couldnt_check"]
    assert "TOP SECRET" not in json.dumps(listed)
    with pytest.raises(ToolError, match="outside the project"):
        t.write_report({"check_id": listed["check_id"], "out_dir": "../elsewhere"})
    (project / "rep").mkdir()
    (project / "rep" / "report.json").symlink_to(secret)
    with pytest.raises(ToolError, match="outside the project"):
        t.write_report({"check_id": listed["check_id"], "out_dir": "rep"})
    assert secret.read_text().startswith("TOP SECRET")


def test_no_network_unless_asked(project):
    class Recording:
        asked = []

        def fetch(self, entry):
            self.asked.append(entry)
            return Source(error="offline test")

    t = Tools(Project(str(project)), fetcher=Recording())
    t.check_citations({"paper": "paper.tex"})
    assert not Recording.asked
    t.check_citations({"paper": "paper.tex", "fetch": True})
    assert Recording.asked


def test_long_source_read_in_parts(project):
    long = "filler words here. " * 2000 + "The widget improved latency by exactly forty percent overall."
    (project / "sources" / "okafor2031naps.txt").write_text(long)
    t = Tools(Project(str(project)))
    ident = t.check_citations({"paper": "paper.tex", "sources_dir": "sources"})["check_id"]
    first = t.get_passages({"check_id": ident, "claim_id": "c1", "part": 1})
    assert first["parts"] == 4 and len(first["passages"]) < 13_000
    verdict = {"check_id": ident, "claim_id": "c1", "verdict": "not_supported", "reason": "differs"}
    assert "only selected excerpts" in t.submit_verdict(verdict)["reason"]
    for part in (2, 3, 4):
        t.get_passages({"check_id": ident, "claim_id": "c1", "part": part})
    assert "excerpts" not in t.submit_verdict(verdict)["reason"]


def test_wide_project_folders_are_refused(monkeypatch):
    monkeypatch.chdir("/")
    assert "--root" in Project(env={}).problem


ARGS = {"paper": "paper.tex", "results": "results"}


def test_numbers_with_the_official_client(project):
    names, (checked, found, written, refused) = official(
        project, ("check_numbers", ARGS), ("find_value", {"value": "999999", "results": "results"}),
        ("write_report", ARGS),
        ("check_numbers", {"paper": "../x.tex", "results": "results"}))
    assert names == TOOL_NAMES
    assert checked["status"] == "problems_found"
    assert checked["summary"]["wrong context"] + checked["summary"]["not found"] == 4
    assert all(c["verdict"] != "traced" for c in checked["claims"])
    assert found["count"] == 0
    assert (project / written["report_html"]).is_file() and (project / written["report_json"]).is_file()
    assert "outside the project" in refused


def test_numbers_by_handshake(project):
    _, (checked,) = official(project, ("check_numbers", {**ARGS, "include_traced": True, "limit": 2}), mode="legacy")
    assert len(checked["claims"]) == 2 and checked["next_offset"] == 2


def test_outside_files_and_own_reports_are_not_results(project, tmp_path):
    (tmp_path / "secret.csv").write_text("method,accuracy\nx,0.123456\n")
    (project / "results" / "link.csv").symlink_to(tmp_path / "secret.csv")
    t = Tools(Project(str(project)))
    out = t.find_value({"value": "0.123456", "results": "results"})
    assert out["count"] == 0 and any("outside the project" in w for w in out["warnings"])
    (project / "citeplumb-report").mkdir()
    (project / "citeplumb-report" / "report.json").write_text('{"accuracy": 0.654321}')
    assert t.find_value({"value": "0.654321", "results": "."})["count"] == 0
    for args in ({"results": ".."}, {"results": str(tmp_path / "secret.csv")}):
        with pytest.raises(ToolError, match="outside the project"):
            t.find_value({"value": "1.5", **args})
    with pytest.raises(ToolError, match="outside the project"):
        t.write_report({**ARGS, "out_dir": str(tmp_path / "elsewhere")})
    with pytest.raises(ToolError, match=".tex or .md"):
        t.check_numbers({"paper": "results/eval.csv", "results": "results"})


def test_nothing_checked_is_not_a_pass(project):
    (project / "empty.md").write_text("No numbers here.")
    out = Tools(Project(str(project))).check_numbers({"paper": "empty.md", "results": "results"})
    assert out["status"] == "nothing_checked"


def test_one_report_for_both(project):
    t = Tools(Project(str(project)))
    check_id = t.check_citations({"paper": "paper.tex", "sources_dir": "sources"})["check_id"]
    out = t.write_report({"check_id": check_id, "results": "results"})
    assert out["citations"]["couldnt_check"] == 4 and out["numbers"]["traced"] == 8 and not out["not_run"]
    assert out["status"] == "problems_found" and len(out["not_passed"]) == 8
    with pytest.raises(ToolError, match="different paper"):
        (project / "other.md").write_text("x")
        t.write_report({"check_id": check_id, "paper": "other.md"})
    with pytest.raises(ToolError, match="give check_id"):
        t.write_report({"paper": "paper.tex"})


def test_sources_inside_the_results_folder_are_not_results(project):
    (project / "sources" / "okafor2031naps.txt").write_text("accuracy=0.777777 " * 20)
    t = Tools(Project(str(project)))
    check_id = t.check_citations({"paper": "paper.tex", "sources_dir": "sources"})["check_id"]
    (project / "n.md").write_text("Accuracy is 0.777777.")
    with_id = t.check_numbers({"paper": "n.md", "results": ".", "check_id": check_id})
    assert with_id["summary"]["not found"] == 1


def test_competing_folders_are_listed_and_can_be_chosen(tmp_path):
    for config, value in (("default", 0.81), ("tuned", 0.91)):
        folder = tmp_path / "res" / "adiac" / "mlp" / config
        folder.mkdir(parents=True)
        (folder / "stats.json").write_text('{"accuracy": %s}' % value)
    (tmp_path / "p.tex").write_text("\\begin{document}\nThe accuracy of MLP on Adiac is 91.0\\%.\n\\end{document}\n")

    def check(**more):
        call = request(2, "tools/call", name="check_numbers", arguments={"paper": "p.tex", "results": "res", **more})
        return talk(tmp_path, request(1, "initialize", protocolVersion="2025-06-18", capabilities={},
                                      clientInfo={"name": "t", "version": "0"}), call)[-1]["result"]

    first = json.loads(check()["content"][0]["text"])
    assert first["versions"] == ["default", "tuned"] and first["status"] == "needs_review"
    assert json.loads(check(runs=["tuned"])["content"][0]["text"])["status"] == "all_traced"
