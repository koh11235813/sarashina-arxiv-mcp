import base64
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

CAPTION = re.compile(r"^\s*(fig\.|figure|table)\s*([0-9]+|[IVXLC]+)\s*(?:[.:]|\n)", re.I)
# Text this close to a figure's graphics is one of its labels.
MARGIN = 6
# A table starts (or ends) this close to its caption; anything farther belongs
# to something else, such as the next table or a paragraph's stray last line.
ADJACENT = 25
DPI = 144


@dataclass
class Figure:
    uri: str
    width: int
    first: bool


@dataclass
class Block:
    text: str
    figure: Figure | None = None


def _is_prose(text: str) -> bool:
    # Table bodies come out as one block of many short lines, so word count
    # alone would mistake them for paragraphs.
    lines = [line for line in text.splitlines() if line.strip()]
    words = len(re.findall(r"[A-Za-z]{2,}", text))
    return words >= 10 and sum(map(len, lines)) / len(lines) >= 30


def _is_table(text: str) -> bool:
    return text.lstrip().lower().startswith("table")


class _Page:
    def __init__(self, page: pymupdf.Page) -> None:
        self.page = page
        self.blocks = [b for b in page.get_text("blocks") if b[4].strip()]
        rects = [pymupdf.Rect(d["rect"]) for d in page.get_drawings()]
        rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        # Table rules are zero-height lines, and an empty Rect drops out of a union.
        self.rects = [r + (-0.5, -0.5, 0.5, 0.5) for r in rects if r.width > 1 or r.height > 1]
        half = page.rect.get_area() / 2
        self.boxes = [r + (-2, -2, 2, 2) for r in self.rects if r.get_area() < half]
        self.captions = [i for i, b in enumerate(self.blocks) if CAPTION.match(b[4])]

    def _boxed(self, block) -> bool:
        # Words written inside a drawn box are part of a diagram, however long.
        return any(r.contains(pymupdf.Rect(block[:4])) for r in self.boxes)

    def region(self, index: int, below: bool) -> pymupdf.Rect | None:
        """Find the figure or table captioned by block `index`, below or above it."""
        cap = self.blocks[index]
        cx0, cy0, cx1, cy1 = cap[:4]
        table = _is_table(cap[4])
        others = [
            b for i, b in enumerate(self.blocks) if i != index and b[2] > cx0 and b[0] < cx1
        ]
        stops = [
            b for b in others
            if CAPTION.match(b[4]) or (_is_prose(b[4]) and not self._boxed(b))
        ]
        if below:
            top = cy1
            bottom = min((b[1] for b in stops if b[1] >= cy1), default=self.page.rect.y1)
        else:
            top = max((b[3] for b in stops if b[3] <= cy0), default=self.page.rect.y0)
            bottom = cy0

        def within(r: pymupdf.Rect) -> bool:
            return r.y0 >= top - 2 and r.y1 <= bottom + 2

        labels = [pymupdf.Rect(b[:4]) for b in others if b not in stops and within(pymupdf.Rect(b[:4]))]
        picked = [r for r in self.rects if within(r) and r.x1 > cx0 and r.x0 < cx1]
        if table and not picked and labels:
            # A table drawn without rules: start from the cell nearest the caption.
            picked = [min(labels, key=lambda r: r.y0) if below else max(labels, key=lambda r: r.y1)]
        if not picked:
            return None
        region = pymupdf.Rect(picked[0])
        for r in picked[1:]:
            region |= r
        if table and (region.y0 - cy1 if below else cy0 - region.y1) > ADJACENT:
            return None
        while True:
            grown = region + (-MARGIN, -MARGIN, MARGIN, MARGIN)
            extra = [r for r in labels if r.intersects(grown) and not region.contains(r)]
            if not extra:
                return region
            for r in extra:
                region |= r

    def figures(self, tables_below: bool) -> dict[int, tuple[pymupdf.Rect, bool]]:
        found = {}
        for index in self.captions:
            sides = [tables_below, not tables_below] if _is_table(self.blocks[index][4]) else [False]
            for below in sides:
                region = self.region(index, below)
                if region is not None:
                    found[index] = (region, below)
                    break
        return found

    def render(self, index: int, region: pymupdf.Rect, below: bool) -> Figure:
        cap = self.blocks[index]
        clip = region + (-4, -4, 4, 4)
        if below:
            clip.y0 = max(clip.y0, cap[3])
        else:
            clip.y1 = min(clip.y1, cap[1])
        clip &= self.page.rect
        png = self.page.get_pixmap(clip=clip, dpi=DPI).tobytes("png")
        uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        return Figure(uri, round(clip.width * 96 / 72), first=not below)

    def read(self, tables_below: bool) -> list[Block]:
        found = self.figures(tables_below)
        regions = [region for region, _ in found.values()]
        out = []
        for index, b in enumerate(self.blocks):
            center = pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            inside = any(r.contains(center) for r in regions)
            if inside and index not in self.captions and not _is_prose(b[4]):
                continue
            figure = self.render(index, *found[index]) if index in found else None
            out.append(Block(b[4].strip(), figure))
        return out


def _tables_below(pages: list[_Page]) -> bool:
    """Whether this paper puts tables below their captions, judged by the tables
    that fit on only one side, since a paper keeps one convention throughout."""
    votes = 0
    for page in pages:
        for index in page.captions:
            if _is_table(page.blocks[index][4]):
                below = page.region(index, True) is not None
                above = page.region(index, False) is not None
                votes += (below and not above) - (above and not below)
    return votes >= 0


def read_pages(path: Path, pages_range: tuple[int, int] | None = None) -> list[list[Block]]:
    """Return each page's text blocks in PDF order, with figures and tables cut out
    as images on their caption blocks and the text inside them dropped."""
    with pymupdf.open(path) as doc:
        pages = [
            _Page(page)
            for number, page in enumerate(doc, start=1)
            if pages_range is None or pages_range[0] <= number <= pages_range[1]
        ]
        tables_below = _tables_below(pages)
        return [page.read(tables_below) for page in pages]
