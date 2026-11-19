import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from sarashina_client import webapp

from sarashina_arxiv_mcp import paper, server


def test_server_lists_the_four_tools_with_described_arguments():
    tools = {t.name: t for t in asyncio.run(server.server.list_tools())}

    assert set(tools) == {"translate_paper", "paper_status", "search_paper", "translate_text"}
    schema = tools["search_paper"].input_schema
    assert "English" in schema["properties"]["query"]["description"]
    assert schema["required"] == ["paper", "query"]


def test_translate_paper_returns_the_link_that_opens_the_right_pane(
    isolated, fake_paper, fake_translate, monkeypatch
):
    monkeypatch.setattr(paper, "run", lambda job, api_key: None)

    text = server.translate_paper("https://arxiv.org/abs/2611.22373")

    assert f"[arxiv.2611.22373.html](<{isolated / 'arxiv.2611.22373.html'}>)" in text
    assert "段落: 4（翻訳対象 2、翻訳済み 0）、数式 0" in text
    assert (isolated / "arxiv.2611.22373.html").exists()


def test_translate_paper_during_a_running_job_names_its_page_range():
    job = paper.PaperJob("2611.22373", "1", "HiGAI-Net", "d", [], {})
    paper.JOBS["2611.22373"] = job

    text = server.translate_paper("2611.22373")

    assert "すでに翻訳中です（範囲: 1）" in text
    assert "完了を待ってから" in text


def test_bad_paper_id_reaches_the_model_as_a_tool_error_with_its_reason():
    with pytest.raises(ToolError, match="arXiv ID を読み取れません"):
        server.paper_status("attention is all you need")


def test_missing_api_key_reaches_the_model_as_a_tool_error(isolated, monkeypatch):
    monkeypatch.delenv("SARASHINA_API_KEY")
    monkeypatch.chdir(isolated)

    with pytest.raises(ToolError, match="SARASHINA_API_KEY is not set"):
        server.translate_text("こんにちは", "ja", "en")


def test_paper_status_without_a_job_tells_how_to_resume():
    text = server.paper_status("2611.22373")
    assert "translate_paper を呼ぶと" in text


def test_search_paper_reports_index_progress_until_ready(monkeypatch):
    job = webapp.Job(phase="embedding", embed_done=10, embed_total=120)
    monkeypatch.setattr(paper, "search", lambda *a: (job, None))

    text = server.search_paper("2611.22373", "accuracy")

    assert "埋め込み 10/120" in text
    assert "約 2 分後" in text


def test_search_paper_lists_passages_with_pages_and_cached_translation(monkeypatch):
    job = webapp.Job(status="done", title="HiGAI-Net")
    passages = [(3, "Accuracy is 98.5%.", "精度は 98.5% です。"), (5, "Latency drops.", None)]
    monkeypatch.setattr(paper, "search", lambda *a: (job, passages))

    text = server.search_paper("2611.22373", "accuracy")

    assert "[1] p.3\nAccuracy is 98.5%.\n（訳）精度は 98.5% です。" in text
    assert "[2] p.5\nLatency drops." in text
    assert "[2] p.5\nLatency drops.\n（訳）" not in text
