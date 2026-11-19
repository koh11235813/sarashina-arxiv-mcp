import pytest
from sarashina_client import cache

from sarashina_arxiv_mcp import paper
from sarashina_arxiv_mcp.layout import Block, Figure


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2611.22373", "2611.22373"),
        ("arXiv:2611.22373v2", "2611.22373v2"),
        ("https://arxiv.org/abs/2611.22373", "2611.22373"),
        ("https://arxiv.org/pdf/2611.22373v1.pdf", "2611.22373v1"),
        ("10.48550/arXiv.2611.22373", "2611.22373"),
        ("https://doi.org/10.48550/arXiv.2611.22373", "2611.22373"),
        ("https://arxiv.org/abs/hep-th/9901001", "hep-th/9901001"),
        ("math.GT/0309136", "math.GT/0309136"),
    ],
)
def test_parse_arxiv_id_accepts_ids_urls_and_dois(value, expected):
    assert paper.parse_arxiv_id(value) == expected


def test_parse_arxiv_id_rejects_text_without_an_id():
    with pytest.raises(ValueError):
        paper.parse_arxiv_id("attention is all you need")


def test_html_path_follows_the_doi_suffix(isolated):
    assert paper.html_path("2611.22373") == isolated / "arxiv.2611.22373.html"
    assert paper.html_path("hep-th/9901001").name == "arxiv.hep-th_9901001.html"


def test_short_fragments_are_not_translated():
    assert not paper.needs_translation("I. INTRODUCTION")
    assert not paper.needs_translation("Bulk 900 kB")
    assert paper.needs_translation("We study traffic classification here.")


def test_prepare_writes_english_page_before_any_translation(fake_paper, fake_translate):
    job = paper.prepare("2611.22373", None)

    assert job.progress() == (0, 2)
    assert [p.page for p in job.paragraphs] == [1, 1, 1, 2]
    page = job.path.read_text(encoding="utf-8")
    assert "翻訳待ち" in page
    assert "翻訳中 0/2" in page
    assert fake_translate == []


def test_run_translates_targets_and_saves_them_to_the_shared_cache(fake_paper, fake_translate):
    job = paper.prepare("2611.22373", None)
    paper.run(job, "key")

    assert job.state == "done"
    assert fake_translate == [fake_paper[0][1], fake_paper[1][0]]
    page = job.path.read_text(encoding="utf-8")
    assert "訳:Our hierarchical model" in page
    assert "翻訳完了 2/2" in page
    saved = cache.load_translations(cache.doc_key("https://arxiv.org/pdf/2611.22373"))
    assert len(saved) == 2


def test_second_run_reuses_cached_translations(fake_paper, fake_translate):
    paper.run(paper.prepare("2611.22373", None), "key")
    fake_translate.clear()

    job = paper.prepare("2611.22373", None)
    paper.run(job, "key")

    assert fake_translate == []
    assert job.progress() == (2, 2)


def test_failed_translation_keeps_finished_paragraphs_and_reports_error(
    fake_paper, monkeypatch
):
    def translate(api_key, text, source, target):
        if text.startswith("Our"):
            raise RuntimeError("HTTP 429: busy")
        return "訳"

    monkeypatch.setattr(paper, "translate", translate)
    job = paper.prepare("2611.22373", None)
    paper.run(job, "key")

    assert job.state == "error"
    assert job.progress() == (1, 2)
    assert "HTTP 429: busy" in job.path.read_text(encoding="utf-8")


def test_page_range_numbers_paragraphs_from_its_first_page(fake_paper, fake_translate):
    job = paper.prepare("2611.22373", "3-4")
    assert {p.page for p in job.paragraphs} == {3, 4}


def test_start_translation_returns_running_job_without_downloading_again(monkeypatch):
    job = paper.PaperJob("2611.22373", None, "t", "d", [], {})
    paper.JOBS["2611.22373"] = job
    monkeypatch.setattr(paper, "prepare", lambda *a: pytest.fail("prepare was called"))

    assert paper.start_translation("arXiv:2611.22373", None, "key") == (job, False)


def test_translate_spaces_every_direction_through_one_translator(monkeypatch):
    created, sent = [], []

    class FakeTranslator:
        def __init__(self, api_key, source, target):
            created.append(self)

        def translate(self, text):
            sent.append((self.source, self.target, len(text)))
            return text[:3]

    monkeypatch.setattr(paper, "Translator", FakeTranslator)
    paper.translate("k", "hello", "en", "ja")
    paper.translate("k", "a" * 6000, "ja", "en")

    assert len(created) == 1
    assert sent == [("en", "ja", 5), ("ja", "en", 4800), ("ja", "en", 1200)]


def test_equations_from_the_layout_enter_the_page_but_not_the_translation(
    fake_paper, fake_translate, monkeypatch
):
    equation = Figure("", 0, True, [("<math><mi>E</mi></math>", "(1)")])
    pages = [[Block("Energy is defined below for every particle."), Block("", equation)]]
    monkeypatch.setattr(paper, "read_pages", lambda path, pages_range=None, equations=(): pages)

    job = paper.prepare("2611.22373", None)
    paper.run(job, "key")

    assert job.progress() == (1, 1)
    assert fake_translate == ["Energy is defined below for every particle."]
    assert "<math><mi>E</mi></math>" in job.path.read_text(encoding="utf-8")
