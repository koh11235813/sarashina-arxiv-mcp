import html
import re
from dataclasses import dataclass

from .layout import Figure


@dataclass
class Paragraph:
    page: int
    text: str
    key: str
    translatable: bool
    figure: Figure | None = None


STYLE = """
:root{--bg:#fbfaf7;--fg:#1d1d1f;--muted:#6b6b70;--line:#e3e1dc;--accent:#2f6fde;
--hl:#fff3c4;--card:#fff;--err:#c0392b}
@media (prefers-color-scheme:dark){:root{--bg:#18181a;--fg:#e8e6e3;--muted:#9a9aa0;
--line:#323236;--accent:#7aa7ff;--hl:#3d3620;--card:#222225;--err:#ff7b6b}}
*{box-sizing:border-box}
html{color-scheme:light dark}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.85 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
header{position:sticky;top:0;z-index:1;background:var(--bg);
border-bottom:1px solid var(--line);padding:.6rem 1rem .5rem}
.meta{font-size:.75rem;color:var(--muted)}
h1{font-size:1.05rem;line-height:1.45;margin:.1rem 0}
.status{font-size:.78rem;color:var(--muted)}
.status.busy{color:var(--accent)}
.status.error{color:var(--err)}
nav{display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;margin-top:.45rem;font-size:.78rem}
nav[hidden]{display:none}
nav button{font:inherit;padding:.1rem .65rem;border:1px solid var(--line);border-radius:4px;
background:var(--card);color:var(--fg);cursor:pointer}
nav button[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
nav input{width:4.2em;font:inherit;padding:.05rem .3rem;border:1px solid var(--line);
border-radius:4px;background:var(--card);color:var(--fg)}
#here{margin-left:auto;color:var(--muted);font-variant-numeric:tabular-nums}
main{max-width:76rem;margin:0 auto;padding:.4rem 1rem 5rem}
.page{margin:1.4rem 0 .3rem;font-size:.72rem;color:var(--muted);border-bottom:1px dashed var(--line)}
.para{position:relative;padding:.3rem .4rem .3rem 2.7rem;border-radius:6px;scroll-margin-top:8rem}
.para:hover{background:color-mix(in srgb,var(--accent) 7%,transparent)}
.para.flash{background:var(--hl)}
.num{position:absolute;left:0;top:.42rem;width:2.3rem;text-align:right;font-size:.68rem;
color:var(--muted);font-variant-numeric:tabular-nums;user-select:none}
.para p{margin:0}
.has-ja .en{margin-top:.4rem}
.wait{font-size:.75em;color:var(--accent)}
.fig{margin:.6rem 0 .6rem 2.7rem}
.fig img{display:block;max-width:100%;height:auto;background:#fff;border-radius:4px}
.eq{display:flex;align-items:center;gap:1rem;margin:.3rem 0 .3rem 2.7rem}
.eq math{flex:1 1 auto;min-width:0;font-size:1.1em;padding:.25rem 0;overflow-x:auto;overflow-y:hidden}
.eqno{flex:none;color:var(--muted);font-size:.85em}
body.mode-ja .en,body.mode-ja .frag{display:none}
body.mode-en .ja,body.mode-en .wait{display:none}
@media (min-width:56rem){
body.mode-both .has-ja{display:grid;grid-template-columns:1fr 1fr;gap:1.4rem}
body.mode-both .has-ja .en{margin-top:0}}
"""

# Rewriting the file remounts dsh's preview iframe, so the reader's place
# cannot survive a refresh; the paragraph counter and jump box let them get
# back by number instead.
SCRIPT = """
(()=>{
const body=document.body,nav=document.querySelector('nav');nav.hidden=false;
const buttons=[...nav.querySelectorAll('[data-mode]')];
const setMode=m=>{body.className=body.className.replace(/mode-\\w+/,'mode-'+m);
buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===m)));recount()};
buttons.forEach(b=>b.addEventListener('click',()=>setMode(b.dataset.mode)));
addEventListener('keydown',e=>{if(e.target.tagName==='INPUT')return;
const m={b:'both',j:'ja',e:'en'}[e.key];if(m)setMode(m)});
const paras=[...document.querySelectorAll('.para')],head=document.querySelector('header');
// The Japanese view hides English-only fragments, whose rects then read as top 0
// and would break the ordered search below.
let shown=paras;
const go=n=>{const p=document.getElementById('p'+n);if(!p)return;
p.scrollIntoView({block:'start'});p.classList.add('flash');
setTimeout(()=>p.classList.remove('flash'),1500)};
const jump=document.getElementById('jump');
jump.addEventListener('keydown',e=>{if(e.key==='Enter')go(jump.value)});
const pending=document.getElementById('to-pending');
if(pending)pending.addEventListener('click',()=>{const p=document.querySelector('.pending');
if(p)go(p.dataset.n)});
const here=document.getElementById('here');
const current=()=>{const y=head.offsetHeight+4;let lo=0,hi=shown.length-1;
while(lo<hi){const mid=(lo+hi+1)>>1;
if(shown[mid].getBoundingClientRect().top<=y)lo=mid;else hi=mid-1}return shown[lo]};
const show=()=>{const p=current();
here.textContent='\\u00b6'+p.dataset.n+' / '+paras.length+' \\u00b7 p.'+p.dataset.page};
let frame=0;const later=()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=0;show()})};
addEventListener('scroll',later,{passive:true});
// The preview may run this before its iframe has a size, when every paragraph
// reads as top 0; the resize that gives it a size recounts.
addEventListener('resize',later);
function recount(){shown=paras.filter(p=>p.getClientRects().length);show()}
show();
})();
"""


def _english(text: str) -> str:
    return re.sub(r"(\w)-\n(\w)", r"\1\2", text).replace("\n", " ")


def _japanese(text: str) -> str:
    joined = re.sub(r"(?<=[^\x00-\x7f])\n(?=[^\x00-\x7f])", "", text)
    return joined.replace("\n", " ")


def _paragraph(n: int, para: Paragraph, translation: str | None) -> str:
    english = f'<p class="en" lang="en">{html.escape(_english(para.text))}</p>'
    if not para.translatable:
        kind, body = "frag", english
    elif translation is None:
        kind, body = "pending", '<p class="wait">翻訳待ち</p>' + english
    else:
        japanese = f'<p class="ja">{html.escape(_japanese(translation))}</p>'
        kind, body = "has-ja", japanese + english
    section = (
        f'<section class="para {kind}" id="p{n}" data-n="{n}" data-page="{para.page}">'
        f'<span class="num">¶{n}</span>{body}</section>'
    )
    if para.figure is None:
        return section
    figure = _insert(para.figure)
    return figure + section if para.figure.first else section + figure


def _insert(figure: Figure) -> str:
    """A figure, table or equation, shown once in every view: none is translated."""
    if figure.equations:
        return "".join(
            f'<div class="eq">{mathml}<span class="eqno">{html.escape(label)}</span></div>'
            for mathml, label in figure.equations
        )
    return f'<figure class="fig"><img src="{figure.uri}" width="{figure.width}" alt=""></figure>'


def render_html(
    *,
    paper_id: str,
    title: str,
    pages: str | None,
    paragraphs: list[Paragraph],
    translations: dict[str, str],
    status: str,
    state: str,
) -> str:
    rows, page, n = [], None, 0
    for para in paragraphs:
        if para.page != page:
            page = para.page
            rows.append(f'<div class="page" id="page-{page}">p.{page}</div>')
        if not para.text:
            rows.append(_insert(para.figure))
            continue
        n += 1
        rows.append(_paragraph(n, para, translations.get(para.key)))
    has_pending = any(
        p.translatable and p.key not in translations for p in paragraphs
    )
    status_class = {"translating": "busy", "error": "error"}.get(state, "")
    page_note = f" · pp. {html.escape(pages)}" if pages else ""
    pending_button = (
        '<button type="button" id="to-pending">翻訳待ちへ</button>' if has_pending else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n"
        '<body class="mode-both">\n<header>\n'
        f'<div class="meta">arXiv:{html.escape(paper_id)}{page_note}</div>\n'
        f"<h1>{html.escape(title)}</h1>\n"
        f'<div class="status {status_class}">{html.escape(status)}</div>\n'
        '<nav hidden><button type="button" data-mode="both" aria-pressed="true">対訳</button>'
        '<button type="button" data-mode="ja" aria-pressed="false">日本語</button>'
        '<button type="button" data-mode="en" aria-pressed="false">English</button>'
        f'<label>¶ <input id="jump" type="number" min="1" max="{n}"'
        ' placeholder="番号"></label>'
        f'{pending_button}<span id="here"></span></nav>\n</header>\n'
        "<main>\n" + "\n".join(rows) + "\n</main>\n"
        f"<script>{SCRIPT}</script>\n</body>\n</html>\n"
    )
