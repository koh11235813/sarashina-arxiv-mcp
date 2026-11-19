import pytest

from sarashina_arxiv_mcp import paper
from sarashina_arxiv_mcp.layout import Block


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SARASHINA_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SARASHINA_API_KEY", "test-key")
    monkeypatch.setattr(paper, "OUT_DIR", tmp_path)
    monkeypatch.setattr(paper, "JOBS", {})
    monkeypatch.setattr(paper, "INDEXES", {})
    monkeypatch.setattr(paper, "_translator", None)
    monkeypatch.setattr(paper, "fetch_equations", lambda paper_id: [])
    return tmp_path


@pytest.fixture
def fake_paper(tmp_path, monkeypatch):
    """A two-page paper: a heading fragment, two paragraphs and a table cell."""
    pages = [
        ["I. INTRODUCTION", "We study traffic classifi-\ncation for generative AI services.", "98.5"],
        ["Our hierarchical model reaches high accuracy on real traffic."],
    ]
    monkeypatch.setattr(
        paper, "download_pdf", lambda url: (tmp_path / "paper.pdf", "2611.22373.pdf")
    )
    monkeypatch.setattr(
        paper,
        "read_pages",
        lambda path, pages_range=None, equations=(): [[Block(text) for text in page] for page in pages],
    )
    monkeypatch.setattr(paper, "_pdf_title", lambda path: "HiGAI-Net")
    return pages


@pytest.fixture
def fake_translate(monkeypatch):
    calls = []

    def translate(api_key, text, source, target):
        calls.append(text)
        return "訳:" + text

    monkeypatch.setattr(paper, "translate", translate)
    return calls
