import base64

import pymupdf

from sarashina_arxiv_mcp import layout
from sarashina_arxiv_mcp.arxiv_html import Equation

PROSE = (
    "This paragraph explains the method in plain words so that a reader can follow "
    "the argument without looking at any of the figures on this page."
)


def make_pdf(path, draw):
    doc = pymupdf.open()
    draw(doc.new_page(width=612, height=792))
    doc.save(path)
    return path


def texts(blocks):
    return [b.text.replace("\n", " ") for b in blocks]


def test_figure_above_its_caption_becomes_an_image_and_its_labels_leave_the_text(tmp_path):
    def draw(page):
        page.insert_textbox(pymupdf.Rect(72, 60, 540, 110), PROSE, fontsize=10)
        page.draw_rect(pymupdf.Rect(150, 140, 450, 300))
        page.insert_text((160, 160), "Accuracy", fontsize=8)
        page.insert_textbox(
            pymupdf.Rect(72, 320, 540, 350),
            "Figure 1: Accuracy of the method on a synthetic task.",
            fontsize=10,
        )

    [blocks] = layout.read_pages(make_pdf(tmp_path / "f.pdf", draw))

    assert not any("Accuracy" == t for t in texts(blocks))
    assert texts(blocks)[0].startswith("This paragraph explains")
    caption = blocks[-1]
    assert caption.text.startswith("Figure 1:")
    assert caption.figure.first
    assert abs(caption.figure.width - 300 * 96 / 72) < 20
    png = base64.b64decode(caption.figure.uri.removeprefix("data:image/png;base64,"))
    assert png.startswith(b"\x89PNG")


def test_table_below_its_caption_becomes_an_image_after_the_caption(tmp_path):
    def draw(page):
        page.insert_textbox(
            pymupdf.Rect(72, 60, 540, 80),
            "Table 1: Accuracy of each model on the synthetic benchmark.",
            fontsize=10,
        )
        page.draw_line((150, 85), (450, 85))
        page.insert_text((160, 100), "Model", fontsize=9)
        page.insert_text((400, 100), "Acc", fontsize=9)
        page.insert_text((160, 125), "Ours", fontsize=9)
        page.insert_text((400, 125), "0.95", fontsize=9)
        page.draw_line((150, 135), (450, 135))
        page.insert_textbox(pymupdf.Rect(72, 180, 540, 230), PROSE, fontsize=10)

    [blocks] = layout.read_pages(make_pdf(tmp_path / "t.pdf", draw))

    assert len(blocks) == 2
    assert blocks[0].text.startswith("Table 1:")
    assert blocks[0].figure is not None and not blocks[0].figure.first
    assert blocks[1].text.replace("\n", " ").startswith("This paragraph explains")


def test_paper_that_captions_tables_below_gets_the_table_above_the_caption(tmp_path):
    def draw(page):
        page.draw_line((150, 60), (450, 60))
        page.insert_text((160, 80), "Model", fontsize=9)
        page.insert_text((400, 80), "0.95", fontsize=9)
        page.draw_line((150, 100), (450, 100))
        page.insert_textbox(
            pymupdf.Rect(72, 110, 540, 130),
            "Table 1: Accuracy of each model on the synthetic benchmark.",
            fontsize=10,
        )
        page.insert_textbox(pymupdf.Rect(72, 180, 540, 230), PROSE, fontsize=10)

    [blocks] = layout.read_pages(make_pdf(tmp_path / "acl.pdf", draw))

    assert blocks[0].text.startswith("Table 1:")
    assert blocks[0].figure.first
    assert len(blocks) == 2


def test_stacked_tables_captioned_below_each_keep_their_own_table(tmp_path):
    # Table 1's caption has Table 2 right under it, as on page 7 of BERT; only the
    # paper's convention, learnt from Table 2, says Table 1's table is above it.
    def table(page, y, number):
        page.draw_line((150, y), (450, y))
        page.insert_text((160, y + 20), f"Model {number}", fontsize=9)
        page.insert_text((400, y + 20), "0.95", fontsize=9)
        page.draw_line((150, y + 40), (450, y + 40))
        page.insert_textbox(
            pymupdf.Rect(72, y + 50, 540, y + 70),
            f"Table {number}: Accuracy of each model on benchmark {number}.",
            fontsize=10,
        )

    def draw(page):
        table(page, 60, 1)
        table(page, 135, 2)
        page.insert_textbox(pymupdf.Rect(72, 240, 540, 290), PROSE, fontsize=10)

    [blocks] = layout.read_pages(make_pdf(tmp_path / "stacked.pdf", draw))

    captions = [b for b in blocks if b.text.startswith("Table")]
    assert [b.figure.first for b in captions] == [True, True]
    assert not any(t.startswith("Model") for t in texts(blocks))


def test_body_text_that_mentions_a_figure_is_not_a_caption(tmp_path):
    def draw(page):
        page.insert_textbox(
            pymupdf.Rect(72, 60, 540, 110), "Figure 3 shows " + PROSE, fontsize=10
        )
        page.draw_rect(pymupdf.Rect(150, 140, 450, 300))

    [blocks] = layout.read_pages(make_pdf(tmp_path / "m.pdf", draw))

    assert [b.figure for b in blocks] == [None]


REFERS = (
    "As shown in (1), this paragraph refers to the equation above by its number (1) "
    "in running text, and that reference must stay in the text."
)


def equation_page(page, equation="energy = mass · speed2 + offset", tag="(1)"):
    page.insert_textbox(pymupdf.Rect(72, 60, 540, 110), PROSE, fontsize=10)
    page.insert_text((220, 140), equation, fontsize=10)
    if tag:
        page.insert_text((522, 140), tag, fontsize=10)
    page.insert_textbox(pymupdf.Rect(72, 170, 540, 230), REFERS, fontsize=10)


def test_numbered_equation_is_replaced_by_the_html_mathml_of_the_same_number(tmp_path):
    pdf = make_pdf(tmp_path / "eq.pdf", equation_page)
    html_eq = Equation("(1)", "<math>E</math>", r"energy=mass\cdot speed^{2}+offset")

    [blocks] = layout.read_pages(pdf, None, [html_eq])

    equations = [b for b in blocks if not b.text]
    assert len(equations) == 1
    assert equations[0].figure.equations == [("<math>E</math>", "(1)")]
    assert not any("energy" in b.text for b in blocks)
    assert texts(blocks)[0].startswith("This paragraph")
    assert texts(blocks)[2].startswith("As shown in (1)")


def test_equation_whose_html_text_differs_falls_back_to_an_image(tmp_path):
    pdf = make_pdf(tmp_path / "eq.pdf", equation_page)
    other_version = Equation("(1)", "<math>X</math>", r"\alpha=\beta+qwertyuiop")

    [blocks] = layout.read_pages(pdf, None, [other_version])

    [equation] = [b for b in blocks if not b.text]
    assert equation.figure.equations == []
    assert equation.figure.uri.startswith("data:image/png;base64,")


def test_without_arxiv_html_a_numbered_equation_becomes_an_image(tmp_path):
    [blocks] = layout.read_pages(make_pdf(tmp_path / "eq.pdf", equation_page), None, [])

    [equation] = [b for b in blocks if not b.text]
    assert equation.figure.uri.startswith("data:image/png;base64,")


def test_unnumbered_equation_is_replaced_only_when_its_text_matches(tmp_path):
    pdf = make_pdf(tmp_path / "eq.pdf", lambda page: equation_page(page, tag=""))
    match = Equation(None, "<math>E</math>", r"energy=mass\cdot speed^{2}+offset")
    stranger = Equation(None, "<math>Q</math>", r"qwerty=uiop+asdfgh")

    [matched] = layout.read_pages(pdf, None, [stranger, match])
    [unmatched] = layout.read_pages(pdf, None, [stranger])

    assert [b.figure.equations for b in matched if not b.text] == [[("<math>E</math>", "")]]
    assert all(b.text for b in unmatched)
    assert any("energy" in b.text for b in unmatched)


def test_short_sentence_right_under_a_numbered_equation_stays_in_the_text(tmp_path):
    # It sits within the equation's gathering distance and carries a minus sign,
    # as "where λg is searched in ... 1e−5" did under LightGCN's (16).
    def draw(page):
        equation_page(page)
        page.insert_text((72, 157), "where lambda is chosen in 1e−5.", fontsize=10)

    pdf = make_pdf(tmp_path / "eq.pdf", draw)
    html_eq = Equation("(1)", "<math>E</math>", r"energy=mass\cdot speed^{2}+offset")

    [blocks] = layout.read_pages(pdf, None, [html_eq])

    assert any("lambda is chosen" in t for t in texts(blocks))
    assert [b.figure.equations for b in blocks if not b.text] == [[("<math>E</math>", "(1)")]]
