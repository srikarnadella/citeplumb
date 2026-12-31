import base64
import http.client
import json
import socket
import threading
import time
from pathlib import Path

import pytest

from citeplumb import web

FAKE = str(Path(__file__).parent / "fake_claude.py")
_connect, _getaddrinfo = socket.socket.connect, socket.getaddrinfo


@pytest.fixture
def server(tmp_path, monkeypatch):
    # conftest blocks the network; allow loopback only, for this server
    def loopback(sock, address):
        assert address[0] == "127.0.0.1", "tests must not use the network"
        return _connect(sock, address)

    def resolve(host, *a, **k):
        assert host == "127.0.0.1", "tests must not use the network"
        return _getaddrinfo(host, *a, **k)
    monkeypatch.setattr(socket.socket, "connect", loopback)
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    work = tmp_path / "work"
    work.mkdir()
    app = web.App(work, FAKE, cache_dir=str(tmp_path / "cache"))
    srv = web.make_server(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, app
    srv.shutdown()
    srv.server_close()


def call(server, path, body=None, headers=None, raw=False):
    srv, app = server
    port = srv.server_address[1]
    sent = {"Host": f"127.0.0.1:{port}", "X-Citeplumb-Token": app.token}
    if body is not None:
        sent |= {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
    sent |= headers or {}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
    conn.request("GET" if body is None else "POST", path, data,
                 {k: v for k, v in sent.items() if v is not None})
    r = conn.getresponse()
    text = r.read()
    return r.status, text if raw else json.loads(text)


def upload(name, text):
    return {"name": name, "data": base64.b64encode(text.encode()).decode()}


def wait(server, job):
    for _ in range(200):
        status = call(server, f"/api/job/{job}")[1]
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("did not finish")


def test_binds_loopback_only(server):
    assert server[0].server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("headers", [
    {"Host": "evil.test"}, {"Origin": "http://evil.test"}, {"Origin": "null"}, {"Origin": None},
    {"X-Citeplumb-Token": "wrong"}, {"X-Citeplumb-Token": None}])
def test_other_pages_are_refused(server, headers):
    assert call(server, "/api/prepare", {"example": True}, headers)[0] == 403
    assert server[1].jobs == {}


def test_static_checks_host_but_needs_no_token(server):
    assert call(server, "/", headers={"X-Citeplumb-Token": None}, raw=True)[0] == 200
    assert call(server, "/", headers={"Host": "evil.test"}, raw=True)[0] == 403
    assert call(server, "/../web.py")[0] == 404


def test_size_cap(server, monkeypatch):
    monkeypatch.setattr(web, "MAX_BODY", 10)
    assert call(server, "/api/prepare", {"paper": [upload("a.tex", "x" * 100)]})[0] == 413


def test_example_runs_without_claude(server, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "crash")
    status, plan = call(server, "/api/prepare", {"example": True})
    assert status == 200 and plan["checks"] == 4 and plan["with_file"] == 3 and plan["numbers"] == 12
    assert call(server, "/api/start", {"job": plan["job"]})[0] == 200
    done = wait(server, plan["job"])
    report = done["report"]
    assert report["example"] and report["citations"]["counts"]["supported"] == 1
    assert report["numbers"]["counts"]["traced"] == 8 and report["status"] == "problems"
    assert str(server[1].work) not in json.dumps(done)
    status, page = call(server, f"/api/job/{plan['job']}/report.html", raw=True)
    assert status == 200 and b"scripted sample data" in page


def test_reasons_use_no_command_line_words(server):
    plan = call(server, "/api/prepare", {"example": True})[1]
    call(server, "/api/start", {"job": plan["job"]})
    for row in wait(server, plan["job"])["report"]["citations"]["claims"]:
        assert "--" not in row["reason"] and "fetch" not in row["reason"], row["reason"]
    from citeplumb.cites.sources import resolve
    for entry in (None, {}):
        assert "--" not in resolve("zz", entry, None, None).error


def test_fonts_are_served_locally(server):
    page = call(server, "/app.css", raw=True)[1].decode()
    assert "http" not in page and "/fonts/martian-mono.woff2" in page
    status, font = call(server, "/fonts/martian-mono.woff2", headers={"X-Citeplumb-Token": None}, raw=True)
    assert status == 200 and font[:4] == b"wOF2"
    assert call(server, "/fonts/martian-mono.woff2", headers={"Host": "evil.test"}, raw=True)[0] == 403


def test_uploaded_names_and_inputs_stay_inside(server, tmp_path):
    (tmp_path / "secret.tex").write_text("TOPSECRET \\cite{s}.")
    paper = ("\\begin{document}\\input{../../../secret}\\input{%s}\\input{sec/more}"
             "A claim \\cite{k}.\\end{document}" % (tmp_path / "secret"))
    status, plan = call(server, "/api/prepare", {
        "paper": [upload("p.tex", paper), upload("more.tex", "Another \\cite{m}."),
                  upload("../../escape.bib", "@misc{k, title={T}}")],
        "sources": [upload("/etc/../k.txt", "text"), upload("..\\..\\evil.txt", "x")]})
    assert status == 200
    assert plan["checks"] == 2                      # sec/more is found by name, the secret never
    assert plan["bib"] == ["escape.bib"] and plan["unmatched"] == ["evil.txt"]
    work = server[1].work.resolve()
    written = [p for p in tmp_path.rglob("*") if p.is_file() and p.name != "secret.tex"]
    assert written and all(p.resolve().is_relative_to(work) for p in written)


def test_plain_errors(server):
    for body, words in [({}, "Add your paper"), ({"paper": [{"name": "p.tex", "data": "!!"}]}, "could not be read")]:
        status, out = call(server, "/api/prepare", body)
        assert status == 400 and words in out["error"]
    assert call(server, "/api/prepare", b"not json")[0] == 400


def test_signed_out_is_reported_before_running(server, monkeypatch):
    monkeypatch.setattr(web, "claude_status", lambda b: {"state": "signed_out"})
    plan = call(server, "/api/prepare", {"paper": [upload("p.md", "Claim [@k].")],
                                         "sources": [upload("k.txt", "text")]})[1]
    status, out = call(server, "/api/start", {"job": plan["job"]})
    assert status == 400 and "not ready" in out["error"]


def test_real_judge_path_and_stop(server, monkeypatch):
    monkeypatch.setattr(web, "claude_status", lambda b: {"state": "ready"})
    plan = call(server, "/api/prepare", {"paper": [upload("p.md", "Claim [@k].")],
                                         "sources": [upload("k.txt", "text")]})[1]
    assert call(server, "/api/start", {"job": plan["job"], "model": "--bad"})[0] == 400
    assert call(server, "/api/start", {"job": plan["job"], "fetch": False})[0] == 200
    report = wait(server, plan["job"])["report"]
    assert report["numbers"] is None and report["not_run"]["numbers"]
    report = report["citations"]
    assert report["calls"] == 1 and report["counts"]["couldnt_check"] == 1


def test_status_asks_the_cli(monkeypatch):
    assert web.claude_status("/nonexistent/claude") == {"state": "missing"}
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", "x")
    assert web.claude_status(FAKE) == {"state": "unknown"}


def test_no_arguments_opens_the_app(monkeypatch):
    from citeplumb import cli
    seen = []
    monkeypatch.setattr(web, "main", lambda argv: seen.append(argv) or 0)
    assert cli.main([]) == 0 and seen == [[]]


def test_numbers_only_needs_no_claude(server, monkeypatch):
    monkeypatch.setattr(web, "claude_status", lambda b: {"state": "missing"})
    body = {"paper": [upload("p.md", "Our method reaches 84.2% accuracy [@k].")],
            "results": [upload("run/ours.csv", "method,accuracy\nours,0.8423\n")]}
    plan = call(server, "/api/prepare", body)[1]
    assert plan["numbers"] == 1 and plan["result_files"] == 1 and not plan["can_cite"]
    assert call(server, "/api/start", {"job": plan["job"]})[0] == 400                 # citations need Claude Code
    assert call(server, "/api/start", {"job": plan["job"], "citations": False, "numbers": False})[0] == 400
    assert call(server, "/api/start", {"job": plan["job"], "citations": False})[0] == 200
    done = wait(server, plan["job"])
    report = done["report"]
    assert report["citations"] is None and report["not_run"]["citations"] and report["status"] == "clean"
    assert report["numbers"]["claims"][0]["sources"][0]["file"] == "run/ours.csv"
    assert str(server[1].work) not in json.dumps(done)


def test_hostile_result_names_stay_inside(server, tmp_path):
    names = ["../../evil.csv", "/etc/evil.csv", "..\\..\\evil2.csv", "a/../../b.json", "C:\\x.csv", "x.sh"]
    body = {"paper": [upload("p.md", "Accuracy 0.5")], "results": [upload(n, "acc\n0.5\n") for n in names]}
    assert call(server, "/api/prepare", body)[0] == 200
    job = next(iter(server[1].jobs.values()))
    written = [p.resolve() for p in tmp_path.rglob("*") if p.is_file()]
    results = [p for p in written if p.suffix in (".csv", ".json")]
    assert results and all(p.is_relative_to(job.results_dir.resolve()) for p in results)
    assert not any(p.suffix == ".sh" for p in written)


def test_picker_takes_the_alias_file():
    from pathlib import Path
    ui = Path(__file__).resolve().parents[1] / "citeplumb" / "ui"
    assert "citeplumb-aliases" in (ui / "app.js").read_text() and ".json" in (ui / "index.html").read_text().split('id="paper-input"')[1][:120]


def test_the_app_offers_competing_folders_and_uses_the_ones_ticked(server):
    body = {"paper": [upload("p.tex", "\\begin{document}\nThe accuracy of MLP on Adiac is 91.0\\%.\n\\end{document}\n")],
            "results": [upload(f"adiac/mlp/{config}/stats.json", '{"accuracy": %s}' % value)
                        for config, value in (("default", 0.81), ("tuned", 0.91))]}
    status, plan = call(server, "/api/prepare", body)
    assert status == 200 and plan["versions"] == ["default", "tuned"]
    start = {"job": plan["job"], "citations": False, "numbers": True}
    assert call(server, "/api/start", {**start, "runs": ["../x"]})[0] == 400
    assert call(server, "/api/start", {**start, "runs": ["tuned"]})[0] == 200
    report = wait(server, plan["job"])["report"]
    assert report["numbers"]["counts"]["traced"] == 1 and report["numbers"]["runs"] == ["tuned"]
