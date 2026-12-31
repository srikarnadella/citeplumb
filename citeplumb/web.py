"""The local app: `citeplumb` with no arguments. Listens on 127.0.0.1 only."""
import argparse
import base64
import binascii
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import check
from .cites.extract import MARKDOWN, TEX, extract
from .cites.judge import ClaudeJudge
from .cites.sources import Fetcher, _safe_name, arxiv_id, local_path, open_pdf_url
from .cli import CACHE
from .nums.index import SUFFIXES
from .report import render_html

PACKAGE = Path(__file__).parent
UI = PACKAGE / "ui"
MAX_UPLOAD = 40 * 1024 * 1024
MAX_BODY = MAX_UPLOAD * 4 // 3 + 1024 * 1024     # base64 plus the JSON around it
MAX_FILES = 2000
MODELS = ("haiku", "sonnet", "opus")
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css"), "/press.js": ("press.js", "text/javascript"),
          "/press.css": ("press.css", "text/css"), "/ledger.css": ("ledger.css", "text/css"),
          **{f"/fonts/{f}": (f"fonts/{f}", "font/woff2")
             for f in ("schibsted-grotesk.woff2", "martian-mono.woff2")}}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src data:; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Problem(Exception):
    """Something to tell the person using the app, in plain words."""


EXAMPLE = PACKAGE / "example"


def find_claude(binary="claude"):
    """Full path to the claude CLI, also looking where Finder's short PATH would miss it."""
    home = Path.home()
    extra = [home / ".local/bin", home / ".claude/local", home / ".npm-global/bin",
             Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    path = os.pathsep.join([os.environ.get("PATH", ""), *map(str, extra)])
    return shutil.which(binary, path=path)


def claude_status(binary="claude"):
    """Installed and signed in? Asks the CLI itself; makes no model call."""
    found = find_claude(binary)
    if not found:
        return {"state": "missing"}
    try:
        run = subprocess.run([found, "auth", "status"], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=20)
        signed_in = json.loads(run.stdout)["loggedIn"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return {"state": "unknown"}
    return {"state": "ready" if signed_in else "signed_out"}


def safe_filename(name):
    """One plain file name, whatever was uploaded. Never a path."""
    name = re.split(r"[/\\]", str(name))[-1]
    name = "".join(c for c in _safe_name(name) if c.isprintable()).strip()
    stem, dot, suffix = name.rpartition(".")
    if len(name.encode()) > 180:
        name = stem.encode()[:150].decode(errors="ignore") + dot + suffix[:20]
    if not name:
        raise Problem("One of the files has no usable name.")
    return name


def safe_parts(name):
    """An uploaded path as harmless parts: no roots, no '..', no odd characters. Folder names label the results."""
    parts = []
    for part in re.split(r"[\\/]+", str(name)):
        part = re.sub(r"[^\w.\- +()@=]", "_", part).strip(" .")[:100]
        if part:
            parts.append(part)
    return parts[-8:]


class ScriptedJudge(ClaudeJudge):
    """The example's stand-in: runs demo_claude.py with this Python. No model, no network."""

    def command(self):
        return [sys.executable, str(EXAMPLE / "demo_claude.py")]


class Job:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.paper_dir, self.source_dir = self.folder / "paper", self.folder / "sources"
        self.results_dir = self.folder / "results"
        for path in (self.paper_dir, self.source_dir, self.results_dir):
            path.mkdir()
        self.main = None
        self.example = False
        self.versions = []              # result folders the person may choose between
        self.state = "ready"            # ready, running, done, failed
        self.done = self.total = 0
        self.current = ""
        self.judging = False
        self.stopping = threading.Event()
        self.report = None
        self.error = ""

    def clean(self, text):
        """Hide temporary folder names from anything shown to the person."""
        for folder in (self.source_dir, self.paper_dir, self.results_dir, self.folder):
            for form in (str(folder.resolve()), str(folder)):
                text = text.replace(form + os.sep, "").replace(form, "")
        return text

    def status(self):
        out = {"state": self.state, "done": self.done, "total": self.total, "current": self.current,
               "judging": self.judging, "stopping": self.stopping.is_set(), "error": self.error}
        if self.report:
            out["report"] = self.report
        return out


class App:
    def __init__(self, work, claude_bin="claude", cache_dir=None):
        self.work = Path(work)
        self.claude_bin = claude_bin
        self.cache_dir = cache_dir or CACHE
        self.token = secrets.token_urlsafe(32)
        self.jobs = {}
        self.lock = threading.Lock()

    def _new_job(self):
        with self.lock:
            for ident, old in list(self.jobs.items()):
                if old.state != "running":
                    shutil.rmtree(old.folder, ignore_errors=True)
                    del self.jobs[ident]
            ident = secrets.token_hex(8)
            self.jobs[ident] = Job(tempfile.mkdtemp(dir=self.work))
        return ident, self.jobs[ident]

    def _save(self, job, items, folder):
        for item in items:
            try:
                name = safe_filename(item["name"])
                data = base64.b64decode(item["data"], validate=True)
            except (KeyError, TypeError, binascii.Error, ValueError) as e:
                raise Problem("A file could not be read. Try adding it again.") from e
            (folder / name).write_bytes(data)

    def _save_results(self, job, items):
        for item in items:
            try:
                parts, data = safe_parts(item["name"]), base64.b64decode(item["data"], validate=True)
            except (KeyError, TypeError, binascii.Error, ValueError) as e:
                raise Problem("A results file could not be read. Try adding it again.") from e
            if not parts or Path(parts[-1]).suffix.lower() not in SUFFIXES:
                continue
            target = job.results_dir.joinpath(*parts)
            if job.results_dir.resolve() not in target.resolve().parents:
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            except OSError as e:
                raise Problem(f"Could not save the results file '{parts[-1]}'. Rename it and try again.") from e

    def prepare(self, body):
        """Save the files and say what a run would do. No network, no model calls."""
        ident, job = self._new_job()
        if body.get("example"):
            job.example = True
            for name in ("paper.tex", "refs.bib"):
                shutil.copy(EXAMPLE / name, job.paper_dir / name)
            for name, folder in (("sources", job.source_dir), ("results", job.results_dir)):
                for path in (EXAMPLE / name).iterdir():
                    shutil.copy(path, folder / path.name)
        else:
            paper, sources, results = (body.get(k) or [] for k in ("paper", "sources", "results"))
            if not all(isinstance(group, list) for group in (paper, sources, results)):
                raise Problem("The files could not be read.")
            if len(paper) + len(sources) + len(results) > MAX_FILES:
                raise Problem(f"That is more than {MAX_FILES} files. Choose a narrower results folder.")
            self._save(job, paper, job.paper_dir)
            self._save(job, sources, job.source_dir)
            self._save_results(job, results)
        return {"job": ident, **self.plan(job, body.get("main"))}

    def plan(self, job, main=None):
        files = sorted(job.paper_dir.iterdir())
        papers = [p for p in files if p.suffix.lower() in TEX + MARKDOWN]
        if not papers:
            raise Problem("Add your paper: a .tex or .md file.")

        def is_main(path):
            return "\\begin{document}" in path.read_text(encoding="utf-8", errors="replace")

        chosen = next((p for p in papers if p.name == main), None)
        job.main = chosen or next((p for p in papers if p.suffix.lower() == ".tex" and is_main(p)), papers[0])
        warnings = []
        citations = extract(job.main, warnings, flat=True)
        bib_files = [p for p in files if p.suffix.lower() == ".bib"]
        bib = check.read_bib(bib_files)
        pairs = [(c, k) for c in citations for k in c.keys]
        sources, used = [], set()
        for key in dict.fromkeys(k for _, k in pairs):
            entry, path = bib.get(key), local_path(key, job.source_dir)
            if path:
                how = "file"
                used.add(path.name)
            elif entry and (arxiv_id(entry) or open_pdf_url(entry)):
                how = "fetch"
            else:
                how = "none"
            sources.append({"key": key, "how": how, "title": (entry or {}).get("title", ""),
                            "in_bib": entry is not None, "filename": _safe_name(key),
                            "file": path.name if path else ""})
        how = {s["key"]: s["how"] for s in sources}
        unique = {(c.sentence, k) for c, k in pairs}
        # what each check would cover; the numbers are cheap enough to count for real
        result_files = [p for p in job.results_dir.rglob("*") if p.is_file()]
        numbers = 0
        job.versions = []
        if result_files:
            section, _, records = check.check_numbers(job.main, job.results_dir, flat=True)
            numbers = len(section["claims"])
            job.versions = section["versions"]
            if not records:
                warnings.append("No numbers were found in the results files. CSV, TSV, JSON, JSONL and key=value logs work.")
        return {"main": job.main.name, "papers": [p.name for p in papers], "bib": [p.name for p in bib_files],
                "versions": job.versions,
                "checks": len(pairs), "numbers": numbers, "result_files": len(result_files),
                "can_cite": bool(pairs and (bib_files or used)), "with_file": sum(how[k] == "file" for _, k in unique),
                "with_fetch": sum(how[k] == "fetch" for _, k in unique), "sources": sources,
                "unmatched": sorted(p.name for p in job.source_dir.iterdir() if p.name not in used),
                "warnings": [job.clean(w) for w in warnings], "example": job.example}

    def job(self, ident):
        job = self.jobs.get(ident)
        if not job:
            raise Problem("That check is gone. Add your files again.")
        return job

    def start(self, body):
        job = self.job(body.get("job"))
        model = body.get("model", "haiku")
        max_calls = body.get("max_calls", 20)
        if model not in MODELS or type(max_calls) is not int or not 0 <= max_calls <= 1000:
            raise Problem("Choose a model from the list and a call limit between 0 and 1000.")
        cites, numbers = bool(body.get("citations", True)), bool(body.get("numbers", True))
        runs = body.get("runs") or []
        if not isinstance(runs, list) or not all(name in job.versions for name in runs):
            raise Problem("Choose result folders from the list.")
        numbers = numbers and any(p.is_file() for p in job.results_dir.rglob("*"))
        if not cites and not numbers:
            raise Problem("Choose at least one check. The numbers need results files.")
        binary = self.claude_bin
        if cites and not job.example:
            status = claude_status(binary)["state"]
            if status in ("missing", "signed_out"):
                raise Problem("Claude Code is not ready, and the citation check needs it. Follow the Claude Code steps "
                              "on this page, or check only the numbers.")
            binary = find_claude(binary)
        with self.lock:
            if any(j.state == "running" for j in self.jobs.values()):
                raise Problem("A check is already running.")
            if job.main is None:
                raise Problem("Add your files again.")
            job.state, job.report, job.error = "running", None, ""
            job.stopping.clear()
        judge = ScriptedJudge(model="scripted example") if job.example else ClaudeJudge(binary, model)
        fetch = body.get("fetch", True) and not job.example
        options = {"cites": cites, "numbers": numbers, "judge": judge, "max_calls": max_calls,
                   "fetcher": Fetcher(self.cache_dir) if fetch and cites else None, "runs": runs}
        threading.Thread(target=self._work, args=(job,), kwargs=options, daemon=True).start()
        return {"state": "running"}

    def _work(self, job, cites, numbers, judge, max_calls, fetcher, runs=()):
        def progress(done, total, key, judging):
            job.done, job.total, job.current, job.judging = done, total, key, judging
        try:
            citations, section, sources, not_run = None, None, {}, {}
            if cites:
                bib = [p for p in sorted(job.paper_dir.iterdir()) if p.suffix.lower() == ".bib"]
                citations, sources = check.check_citations(job.main, bib, job.source_dir, fetcher, judge, max_calls,
                                                           progress=progress, stop=job.stopping.is_set, flat=True)
                for row in citations["claims"]:
                    row["source"], row["reason"] = job.clean(row["source"]), job.clean(row["reason"])
            else:
                not_run["citations"] = "Not chosen for this run."
            if numbers:
                section, _, _ = check.check_numbers(job.main, job.results_dir, sources, flat=True, runs=runs)
            else:
                has = any(p.is_file() for p in job.results_dir.rglob("*"))
                not_run["numbers"] = "Not chosen for this run." if has else check.NO_RESULTS
            for part in (citations, section):
                if part:
                    part["warnings"] = [job.clean(w) for w in part["warnings"]]
                    part.update({k: job.clean(part[k]) for k in ("note",) if part.get(k)})
            job.report = check.combine(job.main.name, citations, section, not_run, judge.canned)
            job.state = "done"
        except Exception as e:      # shown in the app rather than lost in the terminal
            job.error, job.state = job.clean(f"{type(e).__name__}: {e}"), "failed"


class Handler(BaseHTTPRequestHandler):
    timeout = 60
    app: App

    def log_message(self, *args):
        pass

    def _send(self, code, body, kind="application/json", extra=()):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for name, value in (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(data))),
                            ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                            ("Referrer-Policy", "no-referrer"), ("Cache-Control", "no-store"), *extra):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _refused(self, post):
        """Reason to refuse, or None. Guards against other web pages and DNS rebinding."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            return "unexpected Host"
        origin = self.headers.get("Origin")
        if (post or origin is not None) and origin not in {f"http://{h}" for h in hosts}:
            return "unexpected Origin"
        if self.path.startswith("/api/") and not secrets.compare_digest(
                self.headers.get("X-Citeplumb-Token", "").encode(), self.app.token.encode()):
            return "missing or old token"
        return None

    def do_GET(self):
        if reason := self._refused(post=False):
            return self._send(403, {"error": reason})
        if self.path in STATIC:
            name, kind = STATIC[self.path]
            return self._send(200, (UI / name).read_bytes(), kind)
        try:
            if self.path == "/api/status":
                return self._send(200, claude_status(self.app.claude_bin))
            if m := re.fullmatch(r"/api/job/(\w+)(/report\.(html|json))?", self.path):
                job = self.app.job(m.group(1))
                if not m.group(2):
                    return self._send(200, job.status())
                if not job.report:
                    raise Problem("There is no report yet.")
                if m.group(3) == "json":
                    body, kind = json.dumps(job.report, indent=2).encode(), "application/json"
                else:
                    body, kind = render_html(job.report).encode(), "text/html"
                return self._send(200, body, kind, [("Content-Disposition",
                                                     f"attachment; filename=citeplumb-report.{m.group(3)}")])
        except Problem as e:
            return self._send(400, {"error": str(e)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        self.close_connection = True      # never reuse a connection with an unread body
        if reason := self._refused(post=True):
            return self._send(403, {"error": reason})
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(415, {"error": "expected JSON"})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            return self._send(413, {"error": "Those files are too large. The limit is 40 MB in total."})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
            if self.path == "/api/prepare":
                return self._send(200, self.app.prepare(body))
            if self.path == "/api/start":
                return self._send(200, self.app.start(body))
            if self.path == "/api/stop":
                self.app.job(body.get("job")).stopping.set()
                return self._send(200, {})
            if self.path == "/api/quit":
                self._send(200, {})
                return threading.Thread(target=self.server.shutdown, daemon=True).start()
            self._send(404, {"error": "not found"})
        except Problem as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            self._send(400, {"error": f"Could not read those files ({type(e).__name__})."})


def make_server(app, port=0):
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


def _interrupt(*_):
    raise KeyboardInterrupt


def main(argv=()):
    p = argparse.ArgumentParser(prog="citeplumb web", description="Open citeplumb in your browser.")
    p.add_argument("--port", type=int, default=0, help="default: any free port")
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p.add_argument("--claude-bin", default="claude", help="claude executable")
    args = p.parse_args(list(argv))
    # closing the Terminal window sends SIGHUP; still remove the uploaded files
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _interrupt)
    with tempfile.TemporaryDirectory(prefix="citeplumb-") as work:
        app = App(work, args.claude_bin)
        try:
            server = make_server(app, args.port)
        except OSError as e:
            print(f"citeplumb: could not start on port {args.port}: {e}", file=sys.stderr)
            return 3
        # the token rides in the fragment, which browsers never send to a server
        url = f"http://127.0.0.1:{server.server_address[1]}/#{app.token}"
        print(f"citeplumb is running at\n\n  {url}\n\nKeep this window open. Press Ctrl+C to quit.", flush=True)
        if not args.no_browser:
            threading.Timer(0.3, webbrowser.open, [url]).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            # a second signal (closing a window often sends several) must not stop the uploads being deleted
            for name in ("SIGINT", "SIGTERM", "SIGHUP"):
                if hasattr(signal, name):
                    signal.signal(getattr(signal, name), signal.SIG_IGN)
            server.server_close()
    return 0
