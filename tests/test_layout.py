import base64

import pymupdf

from sarashina_arxiv_mcp import layout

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


def test_body_text_that_mentions_a_figure_is_not_a_caption(tmp_path):
    def draw(page):
        page.insert_textbox(
            pymupdf.Rect(72, 60, 540, 110), "Figure 3 shows " + PROSE, fontsize=10
        )
        page.draw_rect(pymupdf.Rect(150, 140, 450, 300))

    [blocks] = layout.read_pages(make_pdf(tmp_path / "m.pdf", draw))

    assert [b.figure for b in blocks] == [None]
