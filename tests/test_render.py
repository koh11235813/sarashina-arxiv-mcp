from sarashina_arxiv_mcp.layout import Figure
from sarashina_arxiv_mcp.render import Paragraph, render_html


def render(paragraphs, translations, state="translating"):
    return render_html(
        paper_id="2611.22373",
        title="<b>T</b>",
        pages=None,
        paragraphs=paragraphs,
        translations=translations,
        status="翻訳中",
        state=state,
    )


def test_each_paragraph_gets_its_kind_number_and_page():
    page = render(
        [
            Paragraph(1, "I. INTRODUCTION", "a", False),
            Paragraph(1, "We study traffic here today.", "b", True),
            Paragraph(2, "Pending paragraph with words.", "c", True),
        ],
        {"b": "訳文"},
    )

    assert '<section class="para frag" id="p1" data-n="1" data-page="1">' in page
    assert '<section class="para has-ja" id="p2" data-n="2" data-page="1">' in page
    assert '<section class="para pending" id="p3" data-n="3" data-page="2">' in page
    assert page.count('<div class="page"') == 2
    assert 'id="to-pending"' in page


def test_text_from_the_pdf_and_the_api_is_escaped():
    page = render([Paragraph(1, "<script>x()</script> a b c", "a", True)], {"a": "<img>"})

    assert "<script>x()" not in page
    assert "&lt;script&gt;x()" in page
    assert "&lt;img&gt;" in page
    assert "<title>&lt;b&gt;T&lt;/b&gt;</title>" in page


def test_line_breaks_from_pdf_layout_are_joined():
    page = render(
        [Paragraph(1, "traffic classifi-\ncation for\nservices now", "a", True)],
        {"a": "通信を\n分類する\nAI"},
    )

    assert "traffic classification for services now" in page
    assert "通信を分類する AI" in page


def test_figure_goes_above_its_caption_and_table_below_its_caption():
    figure = Figure("data:image/png;base64,AAAA", 300, first=True)
    table = Figure("data:image/png;base64,BBBB", 200, first=False)
    page = render(
        [
            Paragraph(1, "Fig. 1. A plot of accuracy here.", "a", True, figure),
            Paragraph(1, "TABLE I Results of every model.", "b", True, table),
        ],
        {},
    )

    fig_img = page.index('src="data:image/png;base64,AAAA" width="300"')
    table_img = page.index('src="data:image/png;base64,BBBB" width="200"')
    assert fig_img < page.index('id="p1"') < page.index('id="p2"') < table_img


def test_finished_page_has_no_pending_button():
    page = render([Paragraph(1, "We study traffic here.", "a", True)], {"a": "訳"}, "done")
    assert 'id="to-pending"' not in page


def test_equation_is_shown_once_unnumbered_and_untranslated():
    equation = Figure("", 0, True, [("<math><mi>x</mi></math>", "(1)")])
    page = render(
        [
            Paragraph(1, "We define the quantity below.", "a", True),
            Paragraph(1, "", "", False, equation),
            Paragraph(1, "where x is the input.", "b", True),
        ],
        {"a": "次の量を定義する。", "b": "x は入力である。"},
    )

    assert page.count("<math><mi>x</mi></math>") == 1
    assert '<div class="eq"><math><mi>x</mi></math><span class="eqno">(1)</span></div>' in page
    assert 'id="p2" data-n="2"' in page and 'id="p3"' not in page
    assert 'max="2"' in page
