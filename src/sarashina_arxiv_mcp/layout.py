import base64
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pymupdf

CAPTION = re.compile(r"^\s*(fig\.|figure|table)\s*([0-9]+|[IVXLC]+)\s*(?:[.:]|\n)", re.I)
EQUATION_NUMBER = re.compile(r"\((?:[A-Z]{1,2}\.?)?\d{1,3}(?:\.\d{1,3})?[a-z]?\)")
MATH_SIGN = re.compile(r"[=<>≤≥≈≡∈∑∏∫√·×−±→⊙⊕∂∇]")
# Text this close to a figure's graphics is one of its labels.
MARGIN = 6
# A table starts (or ends) this close to its caption; anything farther belongs
# to something else, such as the next table or a paragraph's stray last line.
ADJACENT = 25
# Pieces of one display equation (fraction parts, aligned rows) sit this close.
EQUATION_GAP = 6
# Character overlap between the PDF pieces and the HTML equation's TeX. A
# numbered match only guards against a different paper version; an unnumbered
# one has nothing else to go on, so it must be near certain.
NUMBERED_MATCH = 0.5
UNNUMBERED_MATCH = 0.8
UNNUMBERED_MIN_LETTERS = 10
# Share of a line's letters that must occur in the equation's TeX for the line
# to count as a piece of it ("where λg is searched..." scores well below).
CONTAINED = 0.75
DPI = 144


class Equation(Protocol):
    tag: str | None
    mathml: str
    tex: str


@dataclass
class Figure:
    uri: str
    width: int
    first: bool
    # (MathML, equation number) pairs, shown instead of the image when present.
    equations: list[tuple[str, str]] = field(default_factory=list)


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


def _letters(text: str) -> Counter:
    return Counter(re.sub(r"[^0-9a-z]", "", text.lower()))


# Not followed by a lowercase letter, so author macros like \maxZ count while
# \delta (det-a) and \infty (inf-ty) do not.
OPERATOR_NAMES = re.compile(
    r"\\(max|min|log|exp|sinh|cosh|tanh|sin|cos|tan|lim|det|arg|sup|inf|ln|Pr|deg|dim|ker|gcd|mod)(?![a-z])"
)
# Fonts whose glyphs come out as stray ASCII (CMEX's ∑ is "P" or "X", √ is "p").
SYMBOL_FONT = re.compile(r"CMEX|CMSY|txex|txsy|Symbol|Extension|LMMathSymbols", re.I)


def _bare(tex: str) -> str:
    """TeX without commands, keeping operator names that print as letters (max)."""
    return re.sub(r"\\[A-Za-z]+", " ", OPERATOR_NAMES.sub(r" \1 ", tex))


def _similarity(tex: str, pdf_text: str) -> float:
    a = _letters(_bare(tex))
    b = _letters(EQUATION_NUMBER.sub(" ", pdf_text))
    total = sum(a.values()) + sum(b.values())
    return 2 * sum((a & b).values()) / total if total else 0.0


def _contained(pdf_text: str, letters: set[str]) -> float:
    """Share of a PDF line's letters and digits that occur in an equation's TeX;
    a line of symbols only (∑, brackets) counts as contained."""
    found = _letters(pdf_text)
    total = sum(found.values())
    return sum(n for c, n in found.items() if c in letters) / total if total else 1.0


def _center(b) -> pymupdf.Point:
    return pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


@dataclass
class _Line:
    block: int
    rect: pymupdf.Rect
    text: str
    spans: list[dict]

    @property
    def letters(self) -> str:
        """The line's text without symbol-font glyphs, for matching against TeX."""
        return "".join(s["text"] for s in self.spans if not SYMBOL_FONT.search(s["font"]))


@dataclass
class _Anchor:
    tag: str
    line: int
    column: tuple[float, float]


@dataclass
class _Placement:
    # Equations are placed by lines, not blocks: PyMuPDF can put a run-in heading
    # and an equation into one block, and the heading must stay in the text.
    lines: set[int]
    region: pymupdf.Rect
    order: tuple[int, float, float]
    tags: list[str] = field(default_factory=list)
    # Only the lines touching the equation number's row, for when the wider
    # gathering swallowed the next display of a derivation.
    tight: tuple[set[int], pymupdf.Rect] | None = None
    # Lines gathered by position alone, for an image when the HTML text disagrees.
    plain: tuple[set[int], pymupdf.Rect] | None = None
    equations: list[int] = field(default_factory=list)
    figure: Figure | None = None


class _Page:
    def __init__(self, page: pymupdf.Page) -> None:
        self.page = page
        self.blocks = [b for b in page.get_text("blocks") if b[4].strip()]
        index = {b[5]: i for i, b in enumerate(self.blocks)}
        # Same flags as "blocks", so the block numbers line up.
        self.lines = [
            _Line(index[b["number"]], pymupdf.Rect(line["bbox"]), text, line["spans"])
            for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_BLOCKS)["blocks"]
            if b["type"] == 0 and b["number"] in index
            for line in b["lines"]
            if (text := "".join(s["text"] for s in line["spans"])).strip()
        ]
        self.prose = {i for i, b in enumerate(self.blocks) if _is_prose(b[4])}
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

    # ---- figures and tables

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

    def _crop(self, clip: pymupdf.Rect) -> tuple[str, int]:
        clip &= self.page.rect
        png = self.page.get_pixmap(clip=clip, dpi=DPI).tobytes("png")
        return "data:image/png;base64," + base64.b64encode(png).decode("ascii"), round(clip.width * 96 / 72)

    def render(self, index: int, region: pymupdf.Rect, below: bool) -> Figure:
        cap = self.blocks[index]
        clip = region + (-4, -4, 4, 4)
        if below:
            clip.y0 = max(clip.y0, cap[3])
        else:
            clip.y1 = min(clip.y1, cap[1])
        return Figure(*self._crop(clip), first=not below)

    # ---- display equations

    def _free(self, excluded: list[pymupdf.Rect], claimed: set[int]) -> list[int]:
        """Lines that may be pieces of a display equation: outside paragraphs,
        captions and figures."""
        return [
            i for i, line in enumerate(self.lines)
            if i not in claimed and line.block not in self.prose and line.block not in self.captions
            and not any(r.contains(_center(self.blocks[line.block])) for r in excluded)
        ]

    def column(self, x0: float, x1: float) -> tuple[float, float]:
        """The text column holding x0..x1, judged by the paragraphs overlapping it."""
        overlapping = [self.blocks[i] for i in self.prose if self.blocks[i][2] > x0 and self.blocks[i][0] < x1]
        if not overlapping:
            return x0, x1
        return min(b[0] for b in overlapping), max(b[2] for b in overlapping)

    def anchors(self, free: list[int]) -> list[_Anchor]:
        """Equation numbers set apart at the right edge of a text column."""
        # PyMuPDF sometimes files a number's own line under the next paragraph.
        alone = [
            i for i, line in enumerate(self.lines)
            if line.block in self.prose and EQUATION_NUMBER.fullmatch("".join(line.text.split()))
        ]
        found = []
        for i in free + alone:
            spans = [s for s in self.lines[i].spans if s["text"].strip()]
            for start in range(len(spans) - 1, max(len(spans) - 4, 0) - 1, -1):
                tag = "".join("".join(s["text"] for s in spans[start:]).split())
                if not EQUATION_NUMBER.fullmatch(tag):
                    continue
                if start and spans[start]["bbox"][0] - spans[start - 1]["bbox"][2] < 10:
                    break
                right = max(s["bbox"][2] for s in spans[start:])
                column = self.column(spans[start]["bbox"][0], right)
                if right >= column[1] - 8:
                    found.append(_Anchor(tag, i, column))
                break
        return found

    def _joins(self, i: int, column: tuple[float, float]) -> bool:
        # A display equation is indented or centred; a line flush with the column
        # edge is a heading or a paragraph's first line unless it carries math.
        line = self.lines[i]
        return line.rect.x0 >= column[0] + 15 or bool(MATH_SIGN.search(line.text))

    def numbered(
        self, anchors: list[_Anchor], free: list[int], number: int, texs: list[str | None]
    ) -> list[_Placement]:
        """Gather around each equation number the lines of its equation. When the
        number's HTML equation is known (`texs`), a line joins only if its letters
        occur in that TeX, which keeps out a following sentence or the next display."""
        anchor_lines = {a.line for a in anchors}

        def mid(i: int) -> float:
            return (self.lines[i].rect.y0 + self.lines[i].rect.y1) / 2

        def in_column(i: int, anchor: _Anchor) -> bool:
            r = self.lines[i].rect
            # A long equation may run into the gutter, but not into the next column.
            return r.x0 >= anchor.column[0] - 2 and r.x1 <= anchor.column[1] + 20

        nearest = {}
        for i in free:
            near = [a for a in anchors if in_column(i, a)]
            if near and i not in anchor_lines:
                nearest[i] = min(near, key=lambda a: abs(mid(a.line) - mid(i)))

        def gather(anchor: _Anchor, tex: str | None, gap: float) -> set[int]:
            letters = set(_letters(_bare(tex))) if tex is not None else None
            members = {anchor.line}
            region = pymupdf.Rect(self.lines[anchor.line].rect)
            grew = True
            while grew:
                grew = False
                for i in free:
                    r = self.lines[i].rect
                    if i in members or i in anchor_lines or not in_column(i, anchor):
                        continue
                    if r.y0 > region.y1 + gap or r.y1 < region.y0 - gap:
                        continue
                    if letters is None:
                        if nearest.get(i) is not anchor or not self._joins(i, anchor.column):
                            continue
                    elif _contained(self.lines[i].letters, letters) < CONTAINED:
                        continue
                    members.add(i)
                    region |= r
                    grew = True
            return members

        def settle(groups: list[set[int]]) -> list[tuple[set[int], pymupdf.Rect]]:
            # A line two equations both want goes to the nearer number.
            settled = []
            for k, members in enumerate(groups):
                kept = {
                    i for i in members
                    if i == anchors[k].line
                    or sum(i in g for g in groups) == 1
                    or nearest.get(i) is anchors[k]
                }
                region = pymupdf.Rect(self.lines[anchors[k].line].rect)
                for i in kept:
                    region |= self.lines[i].rect
                settled.append((kept, region))
            return settled

        wide = settle([gather(a, t, EQUATION_GAP) for a, t in zip(anchors, texs)])
        tight = settle([gather(a, t, 2) for a, t in zip(anchors, texs)])
        plain = settle([gather(a, None, EQUATION_GAP) for a in anchors])
        placements = []
        for anchor, (members, region), narrow, positional in zip(anchors, wide, tight, plain):
            placements.append(_Placement(
                members, region, (number, anchor.column[0], region.y0), [anchor.tag],
                tight=narrow, plain=positional,
            ))
        return placements

    def unnumbered(self, free: list[int], number: int) -> list[_Placement]:
        """Clusters of indented lines outside paragraphs that may be unnumbered equations."""
        columns: dict[tuple[float, float], list[int]] = {}
        for i in free:
            r = self.lines[i].rect
            column = self.column(r.x0, r.x1)
            if r.x0 >= column[0] + 15:
                columns.setdefault(column, []).append(i)
        clusters = []
        for column, members in columns.items():
            current = None
            for i in sorted(members, key=lambda i: self.lines[i].rect.y0):
                r = self.lines[i].rect
                if current and r.y0 <= current.region.y1 + EQUATION_GAP:
                    current.lines.add(i)
                    current.region |= r
                else:
                    current = _Placement({i}, pymupdf.Rect(r), (number, column[0], r.y0))
                    clusters.append(current)
        return clusters

    def text(self, lines: set[int]) -> str:
        return " ".join(self.lines[i].text for i in sorted(lines))

    def crop_equation(self, region: pymupdf.Rect) -> Figure:
        return Figure(*self._crop(region + (-3, -3, 3, 3)), first=True)

    # ---- assembly

    def read(self, found: dict[int, tuple[pymupdf.Rect, bool]], placements: list[_Placement]) -> list[Block]:
        regions = [region for region, _ in found.values()]
        owner = {i: p for p in placements for i in p.lines}
        first = {min(p.lines) for p in placements}
        out = []
        for index, b in enumerate(self.blocks):
            lines = [i for i, line in enumerate(self.lines) if line.block == index]
            if any(i in owner for i in lines):
                # Keep the block's other lines as text, around its equation.
                run = []
                for i in lines:
                    if i not in owner:
                        run.append(self.lines[i].text)
                        continue
                    if run:
                        out.append(Block("\n".join(run).strip()))
                        run = []
                    if i in first:
                        out.append(Block("", owner[i].figure))
                if run:
                    out.append(Block("\n".join(run).strip()))
                continue
            inside = any(r.contains(_center(b)) for r in regions)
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


def _candidates(pages: list[_Page], anchors: list[list[_Anchor]], equations) -> dict[tuple[int, int], int]:
    """The HTML equation each number names, taken in reading order so that a
    number reused later in the paper (an appendix) gets the later equation."""
    ordered = sorted(
        ((pi, a) for pi, page_anchors in enumerate(anchors) for a in page_anchors),
        key=lambda item: (item[0], item[1].column[0], pages[item[0]].lines[item[1].line].rect.y0),
    )
    chosen: dict[tuple[int, int], int] = {}
    last = -1
    for pi, anchor in ordered:
        same = [i for i, e in enumerate(equations) if e.tag == anchor.tag and i not in chosen.values()]
        later = [i for i in same if i > last]
        if later or same:
            chosen[pi, anchor.line] = (later or same)[0]
            last = max(last, chosen[pi, anchor.line])
    return chosen


def _match_numbered(pages, placements, candidates, equations) -> set[int]:
    """Keep each numbered placement's HTML equation if their text agrees."""
    used: set[int] = set()
    for pi, placement, anchor in placements:
        index = candidates.get((pi, anchor.line))
        if index is None:
            continue
        tex, page = equations[index].tex, pages[pi]
        if _similarity(tex, page.text(placement.lines)) < NUMBERED_MATCH:
            lines, region = placement.tight
            if _similarity(tex, page.text(lines)) < NUMBERED_MATCH:
                continue
            placement.lines, placement.region = lines, region
        placement.equations = [index]
        used.add(index)
    return used


def _match_unnumbered(pages, numbered, clusters, equations, used) -> list[tuple[int, _Placement]]:
    """Pair clusters with unnumbered HTML equations that lie between the same
    numbered equations and share almost every character."""
    anchored = sorted((p.order, max(p.equations)) for _, p in numbered if p.equations)
    matched = []
    for pi, cluster in sorted(clusters, key=lambda item: item[1].order):
        low = max((e for order, e in anchored if order < cluster.order), default=-1)
        high = min((e for order, e in anchored if order > cluster.order), default=len(equations))
        text = pages[pi].text(cluster.lines)
        if sum(_letters(text).values()) < UNNUMBERED_MIN_LETTERS:
            continue
        best, score = None, UNNUMBERED_MATCH
        for i in range(low + 1, high):
            if i in used or equations[i].tag is not None:
                continue
            s = _similarity(equations[i].tex, text)
            if s >= score:
                best, score = i, s
        if best is not None:
            cluster.equations = [best]
            used.add(best)
            matched.append((pi, cluster))
    return matched


def read_pages(
    path: Path,
    pages_range: tuple[int, int] | None = None,
    equations: list[Equation] = (),
) -> list[list[Block]]:
    """Return each page's text blocks in PDF order, with figures and tables cut out
    as images on their caption blocks, display equations replaced by their MathML
    from `equations` (arXiv HTML) or by an image, and the text inside them dropped."""
    with pymupdf.open(path) as doc:
        pages = [
            _Page(page)
            for number, page in enumerate(doc, start=1)
            if pages_range is None or pages_range[0] <= number <= pages_range[1]
        ]
        tables_below = _tables_below(pages)
        found = [page.figures(tables_below) for page in pages]
        excluded = [[region for region, _ in f.values()] for f in found]

        free = [page._free(excluded[pi], set()) for pi, page in enumerate(pages)]
        anchors = [page.anchors(free[pi]) for pi, page in enumerate(pages)]
        candidates = _candidates(pages, anchors, equations)
        triples = []
        for pi, page in enumerate(pages):
            texs = [
                equations[candidates[pi, a.line]].tex if (pi, a.line) in candidates else None
                for a in anchors[pi]
            ]
            for placement, anchor in zip(page.numbered(anchors[pi], free[pi], pi, texs), anchors[pi]):
                triples.append((pi, placement, anchor))
        used = _match_numbered(pages, triples, candidates, equations)
        numbered = [(pi, p) for pi, p, _ in triples]
        for _, p in numbered:
            if not p.equations:
                p.lines, p.region = p.plain
        claimed = [set() for _ in pages]
        for pi, p in numbered:
            claimed[pi] |= p.lines
        clusters = [
            (pi, c)
            for pi, page in enumerate(pages)
            for c in page.unnumbered(page._free(excluded[pi], claimed[pi]), pi)
        ]
        unnumbered = _match_unnumbered(pages, numbered, clusters, equations, used)

        placements: list[list[_Placement]] = [[] for _ in pages]
        for pi, p in numbered + unnumbered:
            page = pages[pi]
            if p.equations:
                pairs = [(equations[i].mathml, equations[i].tag or "") for i in p.equations]
                p.figure = Figure("", 0, True, pairs)
            elif MATH_SIGN.search(page.text(p.lines)) and (
                not equations or any(e.tag in p.tags for e in equations)
            ):
                # Without arXiv HTML, or when the HTML has this number but different
                # text (likely another version), the image is the faithful rendering.
                p.figure = page.crop_equation(p.region)
            if p.figure is not None:
                placements[pi].append(p)
        return [page.read(found[pi], placements[pi]) for pi, page in enumerate(pages)]
