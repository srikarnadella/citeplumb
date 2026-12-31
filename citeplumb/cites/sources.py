"""Get the text of a cited work: local folder first, then arXiv / known open-access hosts."""
import hashlib
import io
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .. import __version__

USER_AGENT = f"citeplumb/{__version__} (citation-support checker; low volume)"
DELAY_SECONDS = 3.0          # arXiv asks for at most one request every three seconds
MAX_BYTES = 30 * 1024 * 1024
# Only hosts that serve their papers free to read. Anything else is never requested.
OPEN_HOSTS = {
    "arxiv.org", "export.arxiv.org", "aclanthology.org", "openreview.net",
    "proceedings.mlr.press", "proceedings.neurips.cc", "papers.nips.cc",
    "openaccess.thecvf.com", "jmlr.org", "www.jmlr.org",
}
_ARXIV_ID = r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)"


@dataclass
class Source:
    text: str = ""
    origin: str = ""             # file path or URL
    abstract_only: bool = False
    error: str = ""              # why there is no text


class NoText(Exception):
    pass


def pdf_text(data):
    from pypdf import PdfReader
    try:
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    except Exception as e:  # pypdf raises many types on damaged files
        raise NoText(f"could not read PDF ({type(e).__name__})") from e
    if len(text.strip()) < 200:
        raise NoText("PDF has no extractable text (scanned image?)")
    return text


def _safe_name(key):
    return re.sub(r"[/\\:*?\"<>|]", "_", key).lstrip(".")


SUFFIXES = (".pdf", ".txt", ".md", ".abstract.txt")


def local_path(key, folder):
    """The file in <folder> that would be used for this key, or None."""
    if not folder:
        return None
    name = _safe_name(key)
    for suffix in SUFFIXES:
        path = Path(folder) / (name + suffix)
        try:
            if path.is_file():
                return path
        except OSError:      # e.g. a key too long to be a file name
            return None
    return None


def from_folder(key, folder):
    """Return a Source for <folder>/<key>.{pdf,txt,md} or <key>.abstract.txt, else None."""
    path = local_path(key, folder)
    if not path:
        return None
    try:
        if path.suffix == ".pdf":
            text = pdf_text(path.read_bytes())
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            raise NoText("file is empty")
        return Source(text, str(path), path.name.endswith(".abstract.txt"))
    except (NoText, OSError) as e:
        return Source(origin=str(path), error=f"{path.name}: {e}")


def arxiv_id(entry):
    eprint = entry.get("eprint", "")
    prefix = (entry.get("archiveprefix") or entry.get("eprinttype") or "arxiv").lower()
    if prefix == "arxiv" and (m := re.fullmatch(rf"(?:arXiv:)?{_ARXIV_ID}", eprint.strip(), re.I)):
        return m.group(1)
    # journal={arXiv} or {CoRR}, with the id in the volume
    if entry.get("journal", "").strip().lower() in ("arxiv", "corr"):
        if m := re.fullmatch(rf"(?:abs/|arXiv:)?{_ARXIV_ID}", entry.get("volume", "").strip(), re.I):
            return m.group(1)
    for name in ("url", "doi", "journal", "note", "howpublished"):
        value = entry.get(name, "")
        if m := re.search(rf"(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.|arxiv\s*:\s*){_ARXIV_ID}", value, re.I):
            return m.group(1)
    return None


def open_pdf_url(entry):
    url = entry.get("url", "").replace("\\", "")
    if not url:
        m = re.search(r"\\url\{([^}]+)\}", entry.get("howpublished", ""))
        url = m.group(1) if m else ""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in OPEN_HOSTS:
        return None
    url = urllib.parse.urlunsplit(parts._replace(scheme="https"))
    if parts.hostname == "openreview.net" and parts.path == "/forum":
        return url.replace("/forum?", "/pdf?")
    if parts.path.endswith(".pdf") or parts.path == "/pdf":
        return url
    if parts.hostname == "aclanthology.org":
        return url.rstrip("/") + ".pdf"
    return None


def _allowed(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.hostname in OPEN_HOSTS


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise NoText("redirected away from the open-access allowlist")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Fetcher:
    def __init__(self, cache_dir, opener=None, sleep=time.sleep, clock=time.time):
        self.cache = Path(cache_dir)
        self.opener = opener or urllib.request.build_opener(_SafeRedirect)
        self.sleep, self.clock = sleep, clock

    def _wait(self):
        stamp = self.cache / "last-request"
        try:
            wait = DELAY_SECONDS - (self.clock() - float(stamp.read_text()))
        except (OSError, ValueError):
            wait = 0
        if wait > 0:
            self.sleep(min(wait, DELAY_SECONDS))
        stamp.write_text(str(self.clock()))

    def get(self, url):
        if not _allowed(url):
            raise NoText("URL is not on the open-access allowlist")
        self.cache.mkdir(parents=True, exist_ok=True)
        cached = self.cache / hashlib.sha256(url.encode()).hexdigest()
        if cached.is_file():
            return cached.read_bytes()
        self._wait()
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with self.opener.open(request, timeout=60) as response:
                data = response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            raise NoText(f"HTTP {e.code} from {urllib.parse.urlsplit(url).hostname}") from e
        except (urllib.error.URLError, OSError) as e:
            raise NoText(f"network error: {getattr(e, 'reason', e)}") from e
        if len(data) > MAX_BYTES:
            raise NoText("download larger than 30 MB")
        temp = cached.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(cached)
        return data

    def _pdf(self, url):
        data = self.get(url)
        if not data.startswith(b"%PDF"):
            # drop it, so an error or challenge page is not cached forever
            (self.cache / hashlib.sha256(url.encode()).hexdigest()).unlink(missing_ok=True)
            raise NoText("server did not return a PDF")
        return pdf_text(data)

    def _abstract(self, ident):
        url = "https://export.arxiv.org/api/query?id_list=" + urllib.parse.quote(ident, safe="/")
        try:
            entry = ET.fromstring(self.get(url)).find("{http://www.w3.org/2005/Atom}entry")
        except ET.ParseError as e:
            raise NoText("arXiv API returned unreadable XML") from e
        atom = "{http://www.w3.org/2005/Atom}"
        summary = entry.findtext(atom + "summary", "").strip() if entry is not None else ""
        title = entry.findtext(atom + "title", "").strip() if entry is not None else ""
        if not summary or title == "Error":
            raise NoText("arXiv has no abstract for this id")
        return f"{title}\n\n{summary}"

    def fetch(self, entry):
        ident = arxiv_id(entry)
        url = f"https://export.arxiv.org/pdf/{ident}" if ident else open_pdf_url(entry)
        if not url:
            return Source(error="no arXiv id or recognised open-access link in the .bib entry, "
                                "so it could not be downloaded; add the file yourself")
        try:
            return Source(self._pdf(url), url)
        except NoText as e:
            if not ident:
                return Source(origin=url, error=str(e))
            try:
                return Source(self._abstract(ident), f"https://arxiv.org/abs/{ident}", abstract_only=True)
            except NoText as e2:
                return Source(origin=url, error=f"{e}; abstract fallback: {e2}")


def resolve(key, entry, folder, fetcher):
    local = from_folder(key, folder)
    if local:
        return local
    if entry is None:
        return Source(error="the key is not in the .bib file, and no file was added for it")
    if fetcher is None:
        return Source(error="no file was added for this source, and downloading was turned off")
    try:
        return fetcher.fetch(entry)
    except Exception as e:  # one bad source must not abort the run
        return Source(error=f"fetch failed ({type(e).__name__}: {e})")
