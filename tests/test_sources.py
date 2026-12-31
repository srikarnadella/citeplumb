import io
import urllib.error

import pytest

from citeplumb.cites import sources
from citeplumb.cites.sources import Fetcher, NoText, arxiv_id, from_folder, open_pdf_url, resolve

ATOM = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>'
        b'<summary>An abstract.</summary></entry></feed>')


class Opener:
    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def open(self, request, timeout):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(response)


def test_ids_and_urls():
    assert arxiv_id({"eprint": "2101.00001v2"}) == "2101.00001v2"
    assert arxiv_id({"journal": "arXiv preprint arXiv:1706.03762"}) == "1706.03762"
    assert arxiv_id({"doi": "10.48550/arXiv.2101.00001"}) == "2101.00001"
    assert arxiv_id({"eprint": "12345", "archiveprefix": "HAL"}) is None
    assert open_pdf_url({"url": "http://aclanthology.org/N19-1423/"}) == "https://aclanthology.org/N19-1423.pdf"
    assert open_pdf_url({"url": "https://openreview.net/forum?id=x"}) == "https://openreview.net/pdf?id=x"


@pytest.mark.parametrize("url", ["https://dl.acm.org/doi/pdf/1.2", "https://arxiv.org.evil.test/a.pdf",
                                 "https://arxiv.org@evil.test/a.pdf", "file:///etc/passwd"])
def test_other_hosts_are_never_requested(tmp_path, url):
    opener = Opener()
    fetcher = Fetcher(tmp_path, opener)
    assert fetcher.fetch({"url": url}).error
    with pytest.raises(NoText):
        fetcher.get(url)
    assert opener.requests == []


def test_redirect_off_the_allowlist_is_refused():
    with pytest.raises(NoText):
        sources._SafeRedirect().redirect_request(None, None, 302, "", {}, "https://paywall.test/x.pdf")


def test_identify_rate_limit_cache(tmp_path):
    opener, slept = Opener(b"one", b"two"), []
    fetcher = Fetcher(tmp_path, opener, sleep=slept.append, clock=lambda: 1000.0)
    assert fetcher.get("https://arxiv.org/pdf/1") == b"one"
    assert fetcher.get("https://arxiv.org/pdf/2") == b"two"
    assert fetcher.get("https://arxiv.org/pdf/1") == b"one"      # cached
    assert len(opener.requests) == 2 and slept == [sources.DELAY_SECONDS]
    assert opener.requests[0].get_header("User-agent").startswith("citeplumb/")


def test_full_text(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "pdf_text", lambda data: "full text")
    opener = Opener(b"%PDF-1.7 x")
    got = Fetcher(tmp_path, opener, sleep=lambda s: None).fetch({"eprint": "2101.00001"})
    assert (got.text, got.abstract_only) == ("full text", False)
    assert opener.requests[0].full_url == "https://export.arxiv.org/pdf/2101.00001"


def test_abstract_fallback_and_total_failure(tmp_path):
    error = urllib.error.HTTPError("u", 404, "nf", {}, None)
    got = Fetcher(tmp_path / "a", Opener(error, ATOM), sleep=lambda s: None).fetch({"eprint": "2101.00001"})
    assert got.abstract_only and "An abstract." in got.text
    down = urllib.error.URLError("blocked")
    got = Fetcher(tmp_path / "b", Opener(down, down), sleep=lambda s: None).fetch({"eprint": "2101.00001"})
    assert not got.text and "blocked" in got.error


def test_non_pdf_is_not_cached(tmp_path):
    fetcher = Fetcher(tmp_path, Opener(b"<html>challenge</html>"), sleep=lambda s: None)
    got = fetcher.fetch({"url": "https://jmlr.org/a.pdf"})
    assert "did not return a PDF" in got.error
    assert [p.name for p in tmp_path.iterdir()] == ["last-request"]


def test_folder(tmp_path):
    (tmp_path / "k.txt").write_text("hello")
    (tmp_path / "a_b.abstract.txt").write_text("abs")
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf")
    assert from_folder("k", tmp_path).text == "hello"
    assert from_folder("a/b", tmp_path).abstract_only
    assert "could not read PDF" in from_folder("bad", tmp_path).error
    assert from_folder("../k", tmp_path) is None
    assert "not in the .bib" in resolve("zz", None, tmp_path, None).error
    assert "turned off" in resolve("zz", {}, tmp_path, None).error


def test_real_pdf(tmp_path):
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    c = reportlab.Canvas(str(tmp_path / "p.pdf"))
    for i in range(12):
        c.drawString(72, 750 - 15 * i, f"Line {i}: the measured effect was small but consistent.")
    c.save()
    assert "measured effect was small" in from_folder("p", tmp_path).text


@pytest.mark.parametrize("volume, expected", [("1412.6980v9", "1412.6980v9"), ("abs/1909.06312", "1909.06312"),
                                              ("35", None)])
def test_arxiv_id_written_as_the_volume(volume, expected):
    from citeplumb.cites.sources import arxiv_id
    journal = "CoRR" if "abs/" in volume else "arXiv"
    assert arxiv_id({"journal": journal, "volume": volume}) == expected
