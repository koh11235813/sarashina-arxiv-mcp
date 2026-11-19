"""Display equations from arXiv's HTML rendering (LaTeXML), as MathML safe to inline."""

import html
import sys
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

URL = "https://arxiv.org/html/{}"

ELEMENTS = {
    "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msub", "msup", "msubsup",
    "munder", "mover", "munderover", "mmultiscripts", "mprescripts", "none", "mfrac",
    "msqrt", "mroot", "mstyle", "mpadded", "mphantom", "menclose", "merror", "mtable",
    "mtr", "mtd",
}
VOID = {"mspace", "mprescripts", "none"}
# HTML elements without an end tag, which must not deepen the nesting count.
HTML_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
ATTRIBUTES = {
    "stretchy", "fence", "separator", "accent", "accentunder", "movablelimits", "largeop",
    "symmetric", "lspace", "rspace", "minsize", "maxsize", "form", "linethickness",
    "columnalign", "rowalign", "columnspan", "rowspan", "columnspacing", "rowspacing",
    "displaystyle", "scriptlevel", "width", "height", "depth", "voffset", "notation",
}
# Chrome's MathML Core renders only mathvariant="normal", so other variants are
# spelled with the Unicode mathematical alphanumerics instead (𝐱, ℝ, 𝒜).
VARIANTS = {
    "bold": "BOLD", "italic": "ITALIC", "bold-italic": "BOLD ITALIC",
    "double-struck": "DOUBLE-STRUCK", "script": "SCRIPT", "bold-script": "BOLD SCRIPT",
    "fraktur": "FRAKTUR", "bold-fraktur": "BOLD FRAKTUR", "sans-serif": "SANS-SERIF",
    "bold-sans-serif": "SANS-SERIF BOLD", "sans-serif-italic": "SANS-SERIF ITALIC",
    "sans-serif-bold-italic": "SANS-SERIF BOLD ITALIC", "monospace": "MONOSPACE",
}
# Letters whose styled forms predate the mathematical block, e.g. ℝ and ℬ.
LETTERLIKE = {"DOUBLE-STRUCK": "DOUBLE-STRUCK", "SCRIPT": "SCRIPT", "FRAKTUR": "BLACK-LETTER"}
# LaTeXML often states the style as a class instead (\textbf, \mathcal).
CLASS_VARIANTS = {"ltx_font_mathcaligraphic": "script", "ltx_font_bold": "bold"}
# Chrome draws a stretchy macron (U+00AF) over bold italic letters almost
# invisibly; the overline character renders as a clear bar.
ACCENTS = str.maketrans({"¯": "‾"})


@dataclass
class Equation:
    tag: str | None
    mathml: str
    tex: str


def _styled(char: str, variant: str) -> str:
    try:
        name = unicodedata.name(char)
    except ValueError:
        return char
    words = name.split()
    if name.startswith(("LATIN ", "GREEK ")) and words[2] == "LETTER":
        case, letter = words[1], " ".join(words[3:])
    elif words[0] == "DIGIT":
        case, letter = "DIGIT", words[1]
    else:
        return char
    candidates = [f"MATHEMATICAL {variant} {case} {letter}"]
    if variant in LETTERLIKE:
        candidates.append(f"{LETTERLIKE[variant]} {case} {letter}")
    for candidate in candidates:
        try:
            return unicodedata.lookup(candidate)
        except KeyError:
            continue
    return char


def _align(side: str) -> str:
    # Chrome ignores columnalign and treats text-align:right as left inside
    # MathML; only the -webkit- values move an mtd's content.
    return f"text-align:-webkit-{side}"


def _safe(value: str) -> bool:
    return all(c.isalnum() or c in " .%-#" for c in value)


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.equations: list[Equation] = []
        self.depth = 0
        self.container = 0       # depth of the open equation table, 0 when none
        self.rows: list[dict] = []
        self.cell: list[str] | None = None
        self.math = 0            # >0 inside <math>
        self.skip = 0            # >0 inside <annotation>
        self.open: list[tuple[str, bool, str]] = []
        self.in_tag = False

    def handle_starttag(self, tag, attrs):
        if tag in HTML_VOID and not self.math:
            return
        self.depth += 1
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if self.math:
            self._math_start(tag, a)
            return
        if tag == "table" and not self.container and (
            "ltx_equation" in classes or "ltx_equationgroup" in classes
        ):
            self.container, self.rows = self.depth, []
        elif not self.container:
            return
        elif tag == "tr" and "ltx_equation" in classes:
            self.rows.append({"cells": [], "tag": None, "tex": []})
        elif tag == "td" and self.rows:
            align = next((c[10:] for c in classes if c in (
                "ltx_align_left", "ltx_align_right", "ltx_align_center")), "center")
            self.rows[-1]["cells"].append({"align": align, "parts": []})
        elif tag == "math" and self.rows and self.rows[-1]["cells"]:
            self.math = 1
            self.cell = self.rows[-1]["cells"][-1]["parts"]
            self.rows[-1]["tex"].append(a.get("alttext", ""))
        elif tag == "span" and self.rows and (
            "ltx_tag_equation" in classes or "ltx_tag_equationgroup" in classes
        ):
            self.in_tag, self.rows[-1]["tag"] = True, ""

    def _math_start(self, tag, a):
        self.math += 1
        if self.skip or tag in ("annotation", "annotation-xml"):
            self.skip += 1
            self.open.append((tag, False, ""))
            return
        if tag not in ELEMENTS:
            self.open.append((tag, False, ""))
            return
        style = a.get("mathvariant", "")
        for name in (a.get("class") or "").split():
            if name.startswith("ltx_mathvariant_"):
                style = name.removeprefix("ltx_mathvariant_")
            style = CLASS_VARIANTS.get(name, style)
        variant = VARIANTS.get(style, "") if tag in ("mi", "mn", "mtext") else ""
        kept = "".join(
            f' {k}="{html.escape(v)}"' for k, v in a.items()
            if k in ATTRIBUTES and v is not None and _safe(v)
        )
        if tag == "mi" and a.get("mathvariant") == "normal":
            kept += ' mathvariant="normal"'
        if tag == "mtd" and (a.get("columnalign") or "").split()[:1] in (["left"], ["right"], ["center"]):
            kept += f' style="{_align(a["columnalign"].split()[0])}"'
        self.cell.append(f"<{tag}{kept}>")
        self.open.append((tag, True, variant))

    def handle_startendtag(self, tag, attrs):
        if self.math and not self.skip and tag in VOID:
            kept = "".join(
                f' {k}="{html.escape(v)}"' for k, v in attrs
                if k in ATTRIBUTES and v is not None and _safe(v)
            )
            self.cell.append(f"<{tag}{kept}/>")

    def handle_endtag(self, tag):
        if self.math:
            self.math -= 1
            if self.math == 0:
                self.cell = None
            elif self.open:
                name, emitted, _ = self.open.pop()
                if self.skip:
                    self.skip -= 1
                elif emitted:
                    self.cell.append(f"</{name}>")
        elif tag == "span":
            self.in_tag = False
        elif tag == "table" and self.container == self.depth:
            self._finish()
            self.container = 0
        self.depth -= 1

    def handle_data(self, data):
        if self.math and not self.skip and self.cell is not None:
            variant = self.open[-1][2] if self.open else ""
            text = "".join(_styled(c, variant) for c in data) if variant else data
            if self.open and self.open[-1][0] == "mo":
                text = text.translate(ACCENTS)
            self.cell.append(html.escape(text, quote=False))
        elif self.in_tag and self.rows:
            self.rows[-1]["tag"] += data

    def _finish(self) -> None:
        rows = [r for r in self.rows if any(c["parts"] for c in r["cells"])]
        for r in rows:
            r["tag"] = "".join((r["tag"] or "").split()) or None
        # Untagged rows (continuations, \nonumber lines) go with the next tagged row.
        groups, pending = [], []
        for r in rows:
            pending.append(r)
            if r["tag"]:
                groups.append(pending)
                pending = []
        if pending:
            if groups:
                groups[-1].extend(pending)
            else:
                groups.append(pending)
        for group in groups:
            tag = next((r["tag"] for r in group if r["tag"]), None)
            self.equations.append(Equation(tag, _mathml(group), " ".join(t for r in group for t in r["tex"])))


def _mathml(rows: list[dict]) -> str:
    cells = [[c for c in r["cells"] if c["parts"]] for r in rows]
    if len(cells) == 1 and len(cells[0]) == 1:
        body = "<mrow>" + "".join(cells[0][0]["parts"]) + "</mrow>"
    else:
        width = max(len(row) for row in cells)
        lines = []
        for row in cells:
            # A continuation line ("= ...") is one left-aligned cell; it belongs
            # under the right-hand sides, not under the left-hand side.
            pad = width - len(row) if row and row[0]["align"] == "left" else 0
            lines.append(
                "<mtr>" + "<mtd></mtd>" * pad + "".join(
                    f'<mtd columnalign="{c["align"]}" style="{_align(c["align"])}">'
                    f'<mrow>{"".join(c["parts"])}</mrow></mtd>'
                    for c in row
                ) + "</mtr>"
            )
        body = '<mtable displaystyle="true">' + "".join(lines) + "</mtable>"
    return f'<math display="block">{body}</math>'


def parse(page: str) -> list[Equation]:
    parser = _Parser()
    parser.feed(page)
    return parser.equations


def fetch(paper_id: str) -> list[Equation]:
    """Return the display equations of the paper's arXiv HTML, or [] if it has none."""
    request = urllib.request.Request(URL.format(paper_id), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            page = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError) as err:
        print(f"no arXiv HTML for {paper_id}: {err}", file=sys.stderr)
        return []
    return parse(page)
