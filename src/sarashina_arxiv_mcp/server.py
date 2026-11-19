import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

import pymupdf
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from . import paper as papers

server = MCPServer(
    "sarashina",
    instructions=(
        "Tools for reading arXiv papers in Japanese with the Sarashina API. "
        "translate_paper writes a bilingual page to /tmp/arxiv.<id>.html; always put the "
        "Markdown link it returns into your reply so the user can open it in the right pane."
    ),
)

PaperArg = Annotated[
    str,
    Field(
        description="arXiv ID, abs/pdf URL or DOI, e.g. 2611.22373, "
        "https://arxiv.org/abs/2611.22373 or 10.48550/arXiv.2611.22373"
    ),
]
PagesArg = Annotated[
    str | None,
    Field(description="Optional PDF page range such as 1-8 (e.g. to skip appendices); default all pages"),
]


@contextmanager
def _reported() -> Iterator[None]:
    # MCPServer hides the text of any exception other than ToolError, which would
    # leave the model unable to tell a bad ID from a missing key or a network error.
    try:
        yield
    except (ValueError, RuntimeError, OSError) as err:
        raise ToolError(str(err)) from err


def _api_key() -> str:
    load_dotenv(".env")
    key = os.environ.get("SARASHINA_API_KEY")
    if not key:
        raise RuntimeError(
            "SARASHINA_API_KEY is not set: put it in .env in the server's working directory"
        )
    return key


def _link(job: papers.PaperJob) -> str:
    return f"[{job.path.name}](<{job.path}>)"


@server.tool()
def translate_paper(paper: PaperArg, pages: PagesArg = None) -> str:
    """Translate an arXiv paper from English to Japanese paragraph by paragraph into a
    bilingual HTML page at /tmp/arxiv.<id>.html (Japanese and English side by side, with
    toggles), which the user reads in dsh's right pane. Returns within seconds while the
    translation continues in the background at about 10 s per paragraph; translations are
    cached, so calling it again after an error or restart resumes where it stopped.
    Figure labels, table cells and other fragments under four words stay in English.
    Do not wait, sleep or poll for the translation to finish: reply to the user at once
    and copy the Markdown link from the result into the reply verbatim. Clicking it is
    the only way to open the page in the right pane, and the page fills in by itself."""
    with _reported():
        job, started = papers.start_translation(paper, pages, _api_key())
    done, total = job.progress()
    head = (
        "翻訳をバックグラウンドで開始しました。"
        if started
        else f"この論文はすでに翻訳中です（範囲: {job.pages or '全ページ'}）。"
        "範囲を変えるには、完了を待ってからもう一度呼んでください。"
    )
    if started and done == total:
        head = "すべての段落がキャッシュ済みだったので、翻訳済みのページを書き出しました。"
    texts = sum(1 for p in job.paragraphs if p.text)
    equations = sum(len(p.figure.equations) for p in job.paragraphs if not p.text and p.figure)
    return (
        f"{head}\n"
        f"- 論文: {job.title}\n"
        f"- 段落: {texts}（翻訳対象 {total}、翻訳済み {done}）、数式 {equations}（訳さずに表示）\n"
        f"- 状態: {job.status()}\n"
        "- HTML は 1 分後に一度、その後は 5 分ごとと完了時に書き直されます。進捗は paper_status で確認できます。\n"
        "完了を待たずに、今すぐ返答して次のリンクをそのまま書いてください（クリックすると右ペインで開き、訳は自動で埋まっていきます）:\n"
        f"{_link(job)}"
    )


@server.tool()
def paper_status(paper: PaperArg) -> str:
    """Report the progress of a translate_paper job: translated and total paragraphs,
    remaining time, any error, and the Markdown link to the HTML page."""
    with _reported():
        paper_id = papers.parse_arxiv_id(paper)
    job = papers.JOBS.get(paper_id)
    if job is None:
        path = papers.html_path(paper_id)
        left = f"前回の {path} は残っています。" if path.exists() else ""
        return (
            f"このサーバーには arXiv:{paper_id} の翻訳ジョブがありません（dsh の再起動で消えた可能性があります）。"
            f"{left}translate_paper を呼ぶと、キャッシュ済みの訳を使って続きから再開します。"
        )
    return f"{job.status()}\n{_link(job)}"


@server.tool()
def search_paper(
    paper: PaperArg,
    query: Annotated[
        str,
        Field(description="Search query in English; translate the user's question first"),
    ],
    pages: PagesArg = None,
) -> str:
    """Find the passages of an arXiv paper most relevant to a query, using Sarashina
    embeddings and reranking over the paper's English text. Use it to answer questions
    about the paper or to explain parts of it, citing the page numbers. Returns up to five
    passages with page numbers and the cached Japanese translation when one exists. The
    first call for a paper builds an embedding index (about one minute per 55 paragraphs);
    until it is ready the tool reports progress, so call it again after the stated wait."""
    with _reported():
        job, passages = papers.search(paper, query, pages, _api_key())
    if job.status == "error":
        return f"インデックスを作れませんでした: {job.error}（もう一度呼ぶと作り直します）"
    if passages is None:
        return (
            f"インデックス作成中です（{job.phase}: 埋め込み {job.embed_done}/{job.embed_total}）。"
            f"約 {papers.index_eta_minutes(job)} 分後にもう一度 search_paper を呼んでください。"
        )
    if not passages:
        return "該当する箇所が見つかりませんでした。"
    blocks = []
    for rank, (page, english, japanese) in enumerate(passages, start=1):
        block = f"[{rank}] p.{page}\n{english}"
        if japanese:
            block += f"\n（訳）{japanese}"
        blocks.append(block)
    return f"{job.title} から「{query}」に近い箇所:\n\n" + "\n\n".join(blocks)


@server.tool()
def translate_text(
    text: Annotated[str, Field(description="Text to translate")],
    source_lang: Literal["en", "ja"] = "en",
    target_lang: Literal["en", "ja"] = "ja",
) -> str:
    """Translate text between English and Japanese with the Sarashina translation API.
    It shares a limit of 6 requests per minute with translate_paper, so it can wait about
    10 s per 4,800 characters while a paper is being translated."""
    with _reported():
        return papers.translate(_api_key(), text, source_lang, target_lang)


def main() -> None:
    # PyMuPDF writes its warnings to stdout by default, which is the MCP channel.
    pymupdf.set_messages(stream=sys.stderr)
    pymupdf.set_log(stream=sys.stderr)
    server.run()
