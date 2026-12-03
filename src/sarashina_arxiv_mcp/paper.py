import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from sarashina_client import cache, webapp
from sarashina_client.pdftranslate import (
    MIN_INTERVAL,
    Translator,
    download_pdf,
    parse_pages,
    split_text,
)
from sarashina_client.rag import EMBED_MAX_CALLS, retrieve

from .arxiv_html import fetch as fetch_equations
from .layout import read_pages
from .render import Paragraph, render_html

OUT_DIR = Path("/tmp")
# Blocks with fewer words are figure labels, table cells and headings; each of them
# costs one translate call, which together would be over half of a paper's calls.
MIN_WORDS = 4
FIRST_REFRESH = 60.0
REFRESH = 300.0
INDEX_WAIT = 20.0

_NEW_ID = re.compile(r"\d{4}\.\d{4,5}(?:v\d+)?")
_OLD_ID = re.compile(r"[a-z][a-z-]*(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?")


def parse_arxiv_id(value: str) -> str:
    match = _NEW_ID.search(value) or _OLD_ID.search(value)
    if match is None:
        raise ValueError(
            f"arXiv ID を読み取れません: {value!r}"
            "（例: 2611.22373 / https://arxiv.org/abs/2611.22373 / 10.48550/arXiv.2611.22373）"
        )
    return match.group(0)


def paper_url(paper_id: str) -> str:
    return f"https://arxiv.org/pdf/{paper_id}"


def html_path(paper_id: str) -> Path:
    return OUT_DIR / f"arxiv.{paper_id.replace('/', '_')}.html"


def needs_translation(text: str) -> bool:
    return len(re.findall(r"[A-Za-z]{2,}", text)) >= MIN_WORDS


_translator: Translator | None = None
_translate_lock = threading.Lock()


def translate(api_key: str, text: str, source: str, target: str) -> str:
    """Translate through one Translator so every caller shares its 30 RPM (2 s) spacing."""
    global _translator
    parts = []
    for chunk in split_text(text):
        with _translate_lock:
            if _translator is None:
                _translator = Translator(api_key, source, target)
            _translator.source, _translator.target = source, target
            parts.append(_translator.translate(chunk))
    return "\n".join(parts)


@dataclass
class PaperJob:
    paper_id: str
    pages: str | None
    title: str
    dockey: str
    paragraphs: list[Paragraph]
    translations: dict[str, str]
    state: str = "translating"
    error: str = ""
    updated: str = ""
    path: Path = field(init=False)

    def __post_init__(self) -> None:
        self.path = html_path(self.paper_id)

    def progress(self) -> tuple[int, int]:
        targets = [p for p in self.paragraphs if p.translatable]
        done = sum(1 for p in targets if p.key in self.translations)
        return done, len(targets)

    def status(self) -> str:
        done, total = self.progress()
        if self.state == "done":
            return f"翻訳完了 {done}/{total} 段落 · {self.updated} 更新"
        if self.state == "error":
            return (
                f"翻訳が止まりました（{self.error}）· {done}/{total} 段落。"
                "translate_paper をもう一度呼ぶと続きから再開します"
            )
        minutes = math.ceil((total - done) * MIN_INTERVAL / 60)
        return (
            f"翻訳中 {done}/{total} 段落 · {self.updated} 時点 · 残り約 {minutes} 分 · "
            "数分ごとに自動更新され、そのたびに先頭へ戻ります（¶ 番号で戻れます）"
        )


def _pdf_title(path: Path) -> str:
    with pymupdf.open(path) as doc:
        return (doc.metadata or {}).get("title", "").strip()


def write_html(job: PaperJob) -> None:
    job.updated = time.strftime("%H:%M")
    text = render_html(
        paper_id=job.paper_id,
        title=job.title,
        pages=job.pages,
        paragraphs=job.paragraphs,
        translations=job.translations,
        status=job.status(),
        state=job.state,
    )
    tmp = job.path.with_name(job.path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, job.path)


def prepare(paper_id: str, pages: str | None) -> PaperJob:
    url = paper_url(paper_id)
    local, name = download_pdf(url)
    pages_range = parse_pages(pages) if pages else None
    start = pages_range[0] if pages_range else 1
    paragraphs = []
    for offset, page in enumerate(read_pages(local, pages_range, fetch_equations(paper_id))):
        for block in page:
            if not block.text:
                # A display equation: shown once, never translated.
                paragraphs.append(Paragraph(start + offset, "", "", False, block.figure))
                continue
            chunks = [c.strip() for c in split_text(block.text) if c.strip()]
            for index, chunk in enumerate(chunks):
                # A figure sits above its caption, a table below its caption.
                edge = 0 if block.figure is None or block.figure.first else len(chunks) - 1
                paragraphs.append(
                    Paragraph(
                        start + offset,
                        chunk,
                        cache.text_hash(chunk),
                        needs_translation(chunk),
                        block.figure if index == edge else None,
                    )
                )
    if not paragraphs:
        raise RuntimeError("PDF からテキストを取り出せませんでした（スキャン PDF は OCR が必要です）")
    dockey = cache.doc_key(url)
    job = PaperJob(
        paper_id=paper_id,
        pages=pages,
        title=_pdf_title(local) or f"arXiv:{paper_id}",
        dockey=dockey,
        paragraphs=paragraphs,
        translations=cache.load_translations(dockey),
    )
    write_html(job)
    return job


def run(job: PaperJob, api_key: str) -> None:
    last_write, writes = time.monotonic(), 1
    try:
        for para in job.paragraphs:
            if not para.translatable or para.key in job.translations:
                continue
            job.translations[para.key] = translate(api_key, para.text, "en", "ja")
            cache.save_translations(job.dockey, job.translations)
            interval = FIRST_REFRESH if writes == 1 else REFRESH
            if time.monotonic() - last_write >= interval:
                write_html(job)
                last_write, writes = time.monotonic(), writes + 1
        job.state = "done"
    except Exception as err:  # noqa: BLE001
        job.state = "error"
        job.error = str(err)
    write_html(job)


JOBS: dict[str, PaperJob] = {}
INDEXES: dict[str, webapp.Job] = {}
_jobs_lock = threading.Lock()


def start_translation(paper: str, pages: str | None, api_key: str) -> tuple[PaperJob, bool]:
    """Return the job for `paper` and whether this call started it."""
    paper_id = parse_arxiv_id(paper)
    with _jobs_lock:
        job = JOBS.get(paper_id)
        if job is not None and job.state == "translating":
            return job, False
        job = prepare(paper_id, pages)
        JOBS[paper_id] = job
    threading.Thread(target=run, args=(job, api_key), daemon=True).start()
    return job, True


def index_eta_minutes(job: webapp.Job) -> int:
    return math.ceil(max(job.embed_total - job.embed_done, 1) / EMBED_MAX_CALLS)


def search(paper: str, query: str, pages: str | None, api_key: str):
    """Return (index job, passages); passages is None while the index is being built."""
    url = paper_url(parse_arxiv_id(paper))
    key = cache.make_key(url, pages)
    with _jobs_lock:
        job = INDEXES.get(key)
        if job is None or job.status == "error":
            job = webapp.Job()
            INDEXES[key] = job
            request = webapp.IndexRequest(url=url, pages=pages)
            threading.Thread(
                target=webapp.run_index, args=(job, request, api_key), daemon=True
            ).start()
    deadline = time.monotonic() + INDEX_WAIT
    while job.status == "running" and time.monotonic() < deadline:
        time.sleep(0.5)
    if job.status != "done":
        return job, None
    translations = cache.load_translations(job.dockey)
    passages = [
        (job.pages[i], job.chunks[i], translations.get(cache.text_hash(job.chunks[i])))
        for i in retrieve(query, job.chunks, job.vectors, api_key)
    ]
    return job, passages
