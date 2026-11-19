import urllib.error

from sarashina_arxiv_mcp import arxiv_html


def equation_table(body: str, tag: str = "", group: bool = False) -> str:
    kind = "ltx_equationgroup" if group else "ltx_equation"
    tag_class = "ltx_tag_equationgroup" if group else "ltx_tag_equation"
    eqno = (
        f'<td rowspan="2" class="ltx_eqn_cell ltx_eqn_eqno"><span class="ltx_tag {tag_class}">{tag}</span></td>'
        if tag else ""
    )
    return f'<table id="S1.E1" class="{kind} ltx_eqn_table"><tbody>{body.replace("EQNO", eqno)}</tbody></table>'


def math(inner: str, tex: str) -> str:
    return (
        f'<math id="S1.E1.m1" class="ltx_Math" alttext="{tex}" display="block">'
        f'<semantics>{inner}<annotation encoding="application/x-tex">{tex}</annotation></semantics></math>'
    )


def test_numbered_equation_becomes_block_mathml_without_annotation_or_ids():
    row = (
        '<tr class="ltx_equation ltx_eqn_row">EQNO<td class="ltx_eqn_cell ltx_align_center">'
        + math('<mrow><mi>y</mi><mo stretchy="false">=</mo><mi>x</mi></mrow>', "y=x")
        + "</td></tr>"
    )
    [eq] = arxiv_html.parse("<p>intro</p>" + equation_table(row, "(1)"))

    assert eq.tag == "(1)"
    assert eq.tex == "y=x"
    assert eq.mathml == (
        '<math display="block"><mrow><mrow><mi>y</mi><mo stretchy="false">=</mo>'
        "<mi>x</mi></mrow></mrow></math>"
    )


def test_numbered_group_keeps_all_rows_under_one_number():
    rows = "".join(
        f'<tr class="ltx_equation ltx_eqn_row">{"EQNO" if i == 0 else ""}'
        f'<td class="ltx_eqn_cell ltx_align_right">{math(f"<mi>a{i}</mi>", f"a{i}")}</td>'
        f'<td class="ltx_eqn_cell ltx_align_left">{math(f"<mo>=</mo><mi>b{i}</mi>", f"=b{i}")}</td></tr>'
        for i in range(2)
    )
    [eq] = arxiv_html.parse(equation_table(rows, "(12)", group=True))

    assert eq.tag == "(12)"
    assert eq.mathml.count("<mtr>") == 2
    assert '<mtd columnalign="right" style="text-align:-webkit-right"><mrow><mi>a0</mi></mrow></mtd>' in eq.mathml
    assert eq.tex == "a0 =b0 a1 =b1"


def test_continuation_line_sits_under_the_right_hand_sides():
    first = (
        '<tr class="ltx_equation">EQNO'
        f'<td class="ltx_eqn_cell ltx_align_right">{math("<mi>E</mi>", "E")}</td>'
        f'<td class="ltx_eqn_cell ltx_align_left">{math("<mo>=</mo><mi>a</mi>", "=a")}</td></tr>'
    )
    continuation = (
        '<tr class="ltx_equation">'
        f'<td class="ltx_eqn_cell ltx_align_left">{math("<mo>=</mo><mi>b</mi>", "=b")}</td></tr>'
    )
    [eq] = arxiv_html.parse(equation_table(first + continuation, "(8)", group=True))

    assert '<mtr><mtd></mtd><mtd columnalign="left" style="text-align:-webkit-left"><mrow><mo>=</mo><mi>b</mi>' in eq.mathml


def test_rows_numbered_separately_become_separate_equations():
    rows = "".join(
        f'<tr class="ltx_equation ltx_eqn_row"><td class="ltx_eqn_cell ltx_align_center">'
        f'{math(f"<mi>r{i}</mi>", f"r{i}")}</td><td class="ltx_eqn_cell ltx_eqn_eqno">'
        f'<span class="ltx_tag ltx_tag_equation">({i + 3})</span></td></tr>'
        for i in range(2)
    )
    eqs = arxiv_html.parse(equation_table(rows, group=True))

    assert [e.tag for e in eqs] == ["(3)", "(4)"]


def test_styles_chrome_cannot_render_become_unicode_letters():
    inner = (
        '<mrow><mi mathvariant="bold">x</mi><mi mathvariant="double-struck">R</mi>'
        '<mi mathvariant="script">B</mi><mi mathvariant="normal">d</mi></mrow>'
    )
    row = f'<tr class="ltx_equation"><td class="ltx_eqn_cell">{math(inner, "t")}</td></tr>'
    [eq] = arxiv_html.parse(equation_table(row))

    assert "<mi>𝐱</mi><mi>ℝ</mi><mi>ℬ</mi>" in eq.mathml
    assert '<mi mathvariant="normal">d</mi>' in eq.mathml
    assert eq.tag is None


def test_markup_outside_the_mathml_whitelist_is_dropped():
    inner = (
        '<mrow><mi onclick="alert(1)" href="javascript:x">a</mi>'
        '<script>alert(1)</script><mtext>&lt;b&gt;</mtext>'
        '<mspace width="1em" style="color:red"/></mrow>'
    )
    row = f'<tr class="ltx_equation"><td class="ltx_eqn_cell">{math(inner, "t")}</td></tr>'
    [eq] = arxiv_html.parse(equation_table(row))

    assert "onclick" not in eq.mathml and "href" not in eq.mathml
    assert "<script" not in eq.mathml
    assert "<mtext>&lt;b&gt;</mtext>" in eq.mathml
    assert '<mspace width="1em"/>' in eq.mathml


def test_paper_without_html_yields_no_equations(monkeypatch):
    def fail(*args, **kwargs):
        raise urllib.error.HTTPError("https://arxiv.org/html/x", 404, "Not Found", {}, None)

    monkeypatch.setattr(arxiv_html.urllib.request, "urlopen", fail)
    assert arxiv_html.fetch("2611.22373") == []


def test_latexml_style_classes_and_faint_macrons_are_made_visible():
    inner = (
        '<mrow><mtext class="ltx_mathvariant_bold">E</mtext>'
        '<mi class="ltx_font_mathcaligraphic">N</mi>'
        '<mover accent="true"><mi>A</mi><mo stretchy="true">¯</mo></mover></mrow>'
    )
    row = f'<tr class="ltx_equation"><td class="ltx_eqn_cell">{math(inner, "t")}</td></tr>'
    [eq] = arxiv_html.parse(equation_table(row))

    assert "<mtext>𝐄</mtext>" in eq.mathml
    assert "<mi>𝒩</mi>" in eq.mathml
    assert '<mo stretchy="true">‾</mo>' in eq.mathml
