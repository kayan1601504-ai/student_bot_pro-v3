"""المستندات المصممة بـ HTML/CSS وتتحوّل PDF بـ WeasyPrint (الـ PDF هو النسخة المصمّمة).

نفس نظام التصميم بتاع Word (ألوان الثيم، خطوط Noto، مقياس الخطوط) لكن بتحكم حقيقي في الصفحة:
غلاف بصفحة كاملة، تبويب ملوّن على حرف الصفحة برقم القسم، فهرس بأرقام صفحات حقيقية، وطباعة بـ bleed وعلامات قص.
كله أوفلاين: مفيش صور ولا خطوط بتتحمّل، والزخرفة SVG/CSS.
"""
import html
import logging
import re
from datetime import date
from pathlib import Path

import config
from i18n import labels, subject_name
from models import ProjectSpec, ResearchResult

log = logging.getLogger(__name__)

FONT_DISPLAY = "'Noto Kufi Arabic','Noto Sans Arabic','DejaVu Sans',sans-serif"
FONT_BODY = "'Noto Naskh Arabic','Noto Sans Arabic','DejaVu Serif',serif"
FONT_UI = "'Noto Sans Arabic','DejaVu Sans',sans-serif"
FONT_LATIN = "'Liberation Sans','DejaVu Sans',sans-serif"
FONT_LATIN_BODY = "'Liberation Serif','DejaVu Serif',serif"


class RendererUnavailable(RuntimeError):
    """WeasyPrint أو مكتبات النظام بتاعته (pango) مش موجودة."""


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def _css_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


_LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,+#/\-_()%:&'’]*[A-Za-z0-9)%+#]|[A-Za-z0-9]")


def rich(text: str, rtl: bool) -> str:
    """نص آمن (escaped). في العربي: أي مقطع إنجليزي/أرقام بيتلف بـ bdi عشان ترتيبه ما يتلخبطش."""
    t = esc(text)
    if not rtl:
        return t
    return _LATIN_RUN.sub(lambda m: f'<bdi dir="ltr">{m.group(0)}</bdi>', t)


def _paras(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"\n+", text) if c.strip()]


# ================================================================ CSS
def css(th, rtl: bool, *, print_mode: bool = False, single: bool = False) -> str:
    disp = FONT_DISPLAY if rtl else FONT_LATIN
    body = FONT_BODY if rtl else FONT_LATIN_BODY
    ui = FONT_UI if rtl else FONT_LATIN
    wash = _mix(th.accent, "FFFFFF", 0.82)
    bleed = "3mm" if print_mode else "0mm"
    cover_page = ("size: A4; margin: 0; bleed: 3mm; marks: crop cross;" if print_mode else "size: A4; margin: 0;")
    if single:  # مستند صفحة واحدة (غلاف/بوستر): مفيش هوامش ولا هوامش علوية/سفلية ولا تبويب
        return f"""
:root {{ --primary:#{th.primary}; --accent:#{th.accent}; --light:#{th.light}; --tint1:#{th.tint1};
        --tint2:#{th.tint2}; --ink:#{th.ink}; --muted:#{th.muted}; --rule:#{th.rule}; --deep:#{th.deep};
        --veil:#{th.veil}; --wash:{wash}; --disp:{disp}; --body:{body}; --ui:{ui}; --bleed:{bleed}; }}
@page {{ size: A4; margin: 0; background: #fff; }}
* {{ box-sizing: border-box; }}
html {{ font-family: var(--body); color: var(--ink); font-size: 13pt; line-height: 1.6; }}
body {{ margin: 0; }}
bdi {{ unicode-bidi: isolate; }}
.hdr {{ display: none; }}
""" + _layout_css(th, rtl, disp, body, ui, wash)
    return f"""
:root {{ --primary:#{th.primary}; --accent:#{th.accent}; --light:#{th.light}; --tint1:#{th.tint1};
        --tint2:#{th.tint2}; --ink:#{th.ink}; --muted:#{th.muted}; --rule:#{th.rule}; --deep:#{th.deep};
        --veil:#{th.veil}; --wash:#{wash}; --disp:{disp}; --body:{body}; --ui:{ui}; --bleed:{bleed}; }}
@page {{ size: A4; margin: 25mm 25mm 24mm 25mm;
  background: #fff;
  @top-center {{ content: string(hdr); font: 8.5pt var(--ui); color: var(--muted); padding-bottom: 3mm;
                 border-bottom: 0.4pt solid var(--rule); width: 100%; direction: {"rtl" if rtl else "ltr"}; }}
  @bottom-center {{ content: string(ftr) {_css_str(labels_page(rtl))}; font: 8.5pt var(--ui); color: var(--muted);
                    direction: {"rtl" if rtl else "ltr"}; }}
  @right-top {{ content: string(secnum); font: bold 10.5pt var(--ui); color: #fff; text-align: center; vertical-align: top;
                direction: ltr; width: 11mm; height: 34mm; margin: 0; padding: 12mm 0 0 0;
                background: linear-gradient(#{th.primary},#{th.primary}) no-repeat; }}
  @right-middle {{ content: ""; width: 11mm; height: 263mm; margin: 0; padding: 0;
                   background: linear-gradient(#{th.accent},#{th.accent}) no-repeat; }}
}}
@page cover {{ {cover_page} background: none; @top-center {{ content: none; border: none }}
  @bottom-center {{ content: none }} @right-top {{ content: none }} }}
@page poster {{ {cover_page} background: none; @top-center {{ content: none; border: none }}
  @bottom-center {{ content: none }} @right-top {{ content: none }} }}
@page plain {{ size: A4; margin: 22mm 22mm 20mm 22mm; background: none; @right-top {{ content: none }}
  @top-center {{ content: string(hdr); font: 8.5pt var(--ui); color: var(--muted); padding-bottom: 3mm;
                 border-bottom: 0.4pt solid var(--rule); width: 100%; }}
  @bottom-center {{ content: string(ftr) {_css_str(labels_page(rtl))}; font: 8.5pt var(--ui); color: var(--muted); }} }}
* {{ box-sizing: border-box; }}
html {{ font-family: var(--body); color: var(--ink); font-size: 13pt; line-height: 1.6; }}
body {{ margin: 0; }}
bdi {{ unicode-bidi: isolate; }}
.hdr {{ string-set: hdr attr(data-t) ftr attr(data-f); font-size: 0; line-height: 0; height: 0; }}
.cover {{ page: cover; position: relative; width: 210mm; height: 297mm; overflow: hidden; break-after: page; }}
.cover .abs {{ position: absolute; }}
.cover .band {{ left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); top: calc(-1 * var(--bleed));
  height: calc(66mm + var(--bleed)); background: var(--primary); color: #fff; padding: calc(17mm + var(--bleed)) 25mm 0; }}
.cover .band .grade {{ font: 10.5pt var(--ui); color: var(--light); letter-spacing: .3pt; margin-bottom: 3mm; }}
.cover .band .subj {{ font: bold 17pt var(--disp); }}
.cover .title-block {{ left: 25mm; right: 25mm; top: 92mm; height: 100mm; overflow: hidden; }}
.cover .kind {{ font: bold 11pt var(--ui); color: var(--accent); letter-spacing: 1pt; margin-bottom: 4mm; }}
.cover h1 {{ font: bold 40pt/1.18 var(--disp); color: var(--primary); margin: 0 0 8mm; }}
.cover .rule {{ width: 46mm; height: 2.2mm; background: var(--accent); }}
.cover .foot {{ left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); bottom: calc(-1 * var(--bleed));
  height: calc(76mm + var(--bleed)); }}
.cover .names {{ position: absolute; left: calc(25mm + var(--bleed)); right: calc(25mm + var(--bleed)); top: 0; height: 33mm;
  background: var(--tint1); border-{"right" if rtl else "left"}: 2.4mm solid var(--accent); padding: 6mm 9mm; }}
.cover .names .by {{ font: bold 14pt var(--body); color: var(--ink); margin-bottom: 2mm; }}
.cover .names .sup {{ font: 10pt var(--body); color: var(--muted); }}
.cover .bottom {{ position: absolute; left: 0; right: 0; bottom: 0; height: calc(38mm + var(--bleed)); background: var(--primary);
  color: #fff; padding: 10mm calc(25mm + var(--bleed)) 0; }}
.cover .bottom .year {{ font: bold 12pt var(--ui); margin-bottom: 2mm; }}
.cover .bottom .school {{ font: 10.5pt var(--ui); color: var(--light); }}
.cover svg {{ position: absolute; left: 0; top: 0; width: 210mm; height: 297mm; }}
.toc h1, .sec h1 {{ font-family: var(--disp); }}
.sec {{ break-before: page; string-set: secnum attr(data-n); }}
.sec h1.h {{ display: flex; align-items: center; gap: 5mm; margin: 0 0 8mm; padding: 4mm 6mm; background: var(--wash);
  border-{"right" if rtl else "left"}: 3.2mm solid var(--accent); font-size: 23pt; line-height: 1.2; color: var(--primary);
  break-after: avoid; }}
.sec h1.h .n {{ font: bold 46pt/1 var(--ui); color: var(--accent); }}
.callout {{ background: var(--tint1); border-{"right" if rtl else "left"}: 1.6mm solid var(--accent); padding: 4mm 6mm; margin: 0 0 6mm;
  break-inside: avoid; }}
.callout .lab {{ font: bold 8.5pt var(--ui); color: var(--accent); letter-spacing: .6pt; margin-bottom: 1.5mm; }}
.callout .tx {{ font: bold 13.5pt/1.5 var(--disp); color: var(--primary); }}
p.b {{ text-align: justify; margin: 0 0 3.2mm; orphans: 3; widows: 3; hyphens: auto; }}
p.b + p.b {{ text-indent: 0; }}
sup.c {{ font: bold 7pt var(--ui); color: var(--accent); }}
.toc {{ break-after: page; }}
.toc h1 {{ font-size: 26pt; color: var(--primary); margin: 0 0 8mm; border-bottom: 1.2mm solid var(--accent); padding-bottom: 3mm; }}
.toc a {{ display: table; width: 100%; padding: 2.4mm 0; color: var(--ink); text-decoration: none;
  border-bottom: 0.4pt dotted var(--rule); }}
.toc a .n {{ display: table-cell; width: 9mm; font: bold 12pt var(--ui); color: #fff; background: var(--accent); min-width: 9mm; text-align: center; padding: 1mm 0; }}
.toc a .t {{ display: table-cell; font: 13pt var(--disp); }}
.toc a .pg {{ font: bold 11pt var(--ui); color: var(--primary); min-width: 12mm; text-align: left; }}
.toc a::after {{ display: table-cell; width: 14mm; content: target-counter(attr(href), page); font: bold 11pt var(--ui); color: var(--primary);
  min-width: 12mm; text-align: left; }}
.src {{ margin: 0; padding: 0; list-style: none; }}
.src li {{ display: flex; gap: 4mm; margin: 0 0 4mm; break-inside: avoid; }}
.src .no {{ font: bold 10pt var(--ui); color: #fff; background: var(--accent); min-width: 8mm; height: 8mm; text-align: center; padding-top: 1.4mm; }}
.src .tt {{ font: bold 11pt/1.4 var(--body); color: var(--ink); }}
.src .url {{ font: 8.5pt/1.35 var(--latin, 'Liberation Sans', sans-serif); color: var(--muted); direction: ltr; text-align: left;
  word-break: break-all; unicode-bidi: isolate; }}
.src .meta {{ font: 8.5pt var(--ui); color: var(--accent); }}
.srcintro {{ font: 11pt var(--ui); color: var(--muted); margin: 0 0 6mm; }}
.mast {{ background: var(--primary); color: #fff; padding: 9mm 10mm; margin: 0 0 9mm; position: relative; }}
.mast::after {{ content: ""; position: absolute; {"left" if rtl else "right"}: 0; top: 0; bottom: 0; width: 5mm; background: var(--accent); }}
.mast h1 {{ font: bold 25pt/1.2 var(--disp); margin: 0 0 3mm; color: #fff; }}
.mast .sub {{ font: 11pt var(--body); color: var(--light); }}
.mast .chip {{ display: inline-block; margin-top: 4mm; font: bold 9pt var(--ui); color: var(--primary); background: var(--light); padding: 1mm 4mm; }}
.card {{ display: flex; margin: 0 0 4.5mm; break-inside: avoid; background: var(--tint1); }}
.card .tick {{ width: 2.6mm; background: var(--accent); }}
.card .tick.alt {{ background: var(--primary); }}
.card .in {{ flex: 1; padding: 4.5mm 7mm; }}
.card .in p {{ margin: 0; text-align: justify; font-size: 14pt; line-height: 1.75; }}
.qa {{ display: flex; margin: 0 0 4mm; break-inside: avoid; }}
.qa .qn {{ width: 11mm; background: var(--accent); color: #fff; font: bold 13pt var(--ui); text-align: center; padding-top: 4mm; }}
.qa .qb {{ flex: 1; background: var(--tint1); padding: 3.5mm 6mm; }}
.qa .q {{ font: bold 12.5pt/1.45 var(--disp); color: var(--primary); margin: 0 0 1.5mm; }}
.qa .a {{ margin: 0; font-size: 12pt; line-height: 1.6; text-align: justify; }}
.sess-h {{ display: flex; align-items: center; gap: 6mm; background: var(--primary); color: #fff; padding: 8mm 10mm; margin: 0 0 8mm;
  position: relative; }}
.sess-h .big {{ font: bold 54pt/1 var(--ui); color: var(--accent); }}
.sess-h .lbl {{ font: bold 9pt var(--ui); color: var(--light); letter-spacing: .8pt; }}
.sess-h h1 {{ font: bold 20pt/1.25 var(--disp); margin: 1mm 0 0; color: #fff; }}
.blk {{ margin: 0 0 6mm; break-inside: avoid; }}
.blk h2 {{ font: bold 14pt var(--disp); color: var(--primary); margin: 0 0 3mm; padding: 1.5mm 4mm; background: var(--wash);
  border-{"right" if rtl else "left"}: 1.8mm solid var(--accent); }}
.blk ul {{ margin: 0; padding: 0; list-style: none; }}
.blk li {{ padding: 1.4mm 0; border-bottom: 0.4pt dotted var(--rule); font-size: 12.5pt; line-height: 1.6; }}
.blk li::before {{ content: "◆"; color: var(--accent); font-size: 8pt; margin-{"left" if rtl else "right"}: 3mm; }}
.blk li.chk::before {{ content: "☐"; font-size: 12pt; }}
.poster {{ page: poster; position: relative; width: 210mm; height: 297mm; overflow: hidden; }}
.poster .ptop {{ position: absolute; left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); top: calc(-1 * var(--bleed));
  height: calc(88mm + var(--bleed)); background: var(--primary); color: #fff; padding: calc(16mm + var(--bleed)) 14mm 0; }}
.poster .meta {{ font: bold 10.5pt var(--ui); color: var(--light); letter-spacing: .4pt; margin-bottom: 4mm; }}
.poster h1 {{ font: bold 30pt/1.15 var(--disp); margin: 0 0 4mm; color: #fff; }}
.poster .sub {{ font: 13pt/1.4 var(--body); color: var(--light); }}
.poster .grid {{ position: absolute; left: 11mm; width: 188mm; top: 98mm; bottom: 40mm; display: flex;
  flex-direction: column; gap: 5.5mm; }}
.prow {{ display: flex; gap: 5.5mm; flex: 1; min-height: 0; }}
.prow .pb {{ flex: 1 1 0; min-width: 0; }}
.pb {{ position: relative; background: var(--tint1); padding: 5mm 6mm 4mm; overflow: hidden; box-sizing: border-box;
  border-{"right" if rtl else "left"}: 3.4mm solid var(--accent); }}
.pb.solid {{ background: var(--primary); color: #fff; }}
.pb.solid h3 {{ color: #fff; }}
.pb .no {{ display: inline-block; background: var(--accent); color: #fff; font: bold 13pt var(--ui); padding: 1mm 3.2mm; margin-bottom: 2.5mm; }}
.pb h3 {{ font: bold 14.5pt/1.2 var(--disp); color: var(--primary); margin: 0 0 2mm; }}
.pb p {{ margin: 0; font-size: 11pt; line-height: 1.55; text-align: justify; }}
.poster .pfoot {{ position: absolute; left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); bottom: calc(-1 * var(--bleed));
  height: calc(30mm + var(--bleed)); background: var(--primary); color: #fff; text-align: center; padding-top: calc(9mm); }}
.poster .pfoot .l1 {{ font: 10.5pt var(--ui); color: var(--light); margin-bottom: 1.5mm; }}
.poster .pfoot .l2 {{ font: bold 12.5pt var(--ui); }}
.plain {{ page: plain; }}
""" + _layout_css(th, rtl, disp, body, ui, wash)


def _layout_css(th, rtl: bool, disp: str, body: str, ui: str, wash: str) -> str:
    """قواعد التصميم المشتركة (غلاف، أقسام، بوستر، جلسات) — نفس الشكل في المستند العادي وصفحة واحدة."""
    return f"""
.cover {{ position: relative; width: 210mm; height: 297mm; overflow: hidden; }}
.cover .abs {{ position: absolute; }}
.cover .band {{ left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); top: calc(-1 * var(--bleed));
  height: calc(66mm + var(--bleed)); background: var(--primary); color: #fff; padding: calc(17mm + var(--bleed)) 25mm 0; }}
.cover .band .grade {{ font: 10.5pt var(--ui); color: var(--light); letter-spacing: .3pt; margin-bottom: 3mm; }}
.cover .band .subj {{ font: bold 17pt var(--disp); }}
.cover .title-block {{ left: 25mm; right: 25mm; top: 92mm; height: 100mm; overflow: hidden; }}
.cover .kind {{ font: bold 11pt var(--ui); color: var(--accent); letter-spacing: 1pt; margin-bottom: 4mm; }}
.cover h1 {{ font: bold 40pt/1.18 var(--disp); color: var(--primary); margin: 0 0 8mm; }}
.cover .rule {{ width: 46mm; height: 2.2mm; background: var(--accent); }}
.cover .foot {{ left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); bottom: calc(-1 * var(--bleed));
  height: calc(76mm + var(--bleed)); }}
.cover .names {{ position: absolute; left: calc(25mm + var(--bleed)); right: calc(25mm + var(--bleed)); top: 0; height: 33mm;
  background: var(--tint1); border-{"right" if rtl else "left"}: 2.4mm solid var(--accent); padding: 6mm 9mm; }}
.cover .names .by {{ font: bold 14pt var(--body); color: var(--ink); margin-bottom: 2mm; }}
.cover .names .sup {{ font: 10pt var(--body); color: var(--muted); }}
.cover .bottom {{ position: absolute; left: 0; right: 0; bottom: 0; height: calc(38mm + var(--bleed)); background: var(--primary);
  color: #fff; padding: 10mm calc(25mm + var(--bleed)) 0; }}
.cover .bottom .year {{ font: bold 12pt var(--ui); margin-bottom: 2mm; }}
.cover .bottom .school {{ font: 10.5pt var(--ui); color: var(--light); }}
.cover svg {{ position: absolute; left: 0; top: 0; width: 210mm; height: 297mm; }}
.mast {{ background: var(--primary); color: #fff; padding: 9mm 10mm; margin: 0 0 9mm; position: relative; }}
.mast::after {{ content: ""; position: absolute; {"left" if rtl else "right"}: 0; top: 0; bottom: 0; width: 5mm; background: var(--accent); }}
.mast h1 {{ font: bold 25pt/1.2 var(--disp); margin: 0 0 3mm; color: #fff; }}
.mast .sub {{ font: 11pt var(--body); color: var(--light); }}
.mast .chip {{ display: inline-block; margin-top: 4mm; font: bold 9pt var(--ui); color: var(--primary); background: var(--light); padding: 1mm 4mm; }}
.card {{ display: flex; margin: 0 0 4.5mm; break-inside: avoid; background: var(--tint1); }}
.card .tick {{ width: 2.6mm; background: var(--accent); }}
.card .tick.alt {{ background: var(--primary); }}
.card .in {{ flex: 1; padding: 4.5mm 7mm; }}
.card .in p {{ margin: 0; text-align: justify; font-size: 14pt; line-height: 1.75; }}
.qa {{ display: flex; margin: 0 0 4mm; break-inside: avoid; }}
.qa .qn {{ width: 11mm; background: var(--accent); color: #fff; font: bold 13pt var(--ui); text-align: center; padding-top: 4mm; }}
.qa .qb {{ flex: 1; background: var(--tint1); padding: 3.5mm 6mm; }}
.qa .q {{ font: bold 12.5pt/1.45 var(--disp); color: var(--primary); margin: 0 0 1.5mm; }}
.qa .a {{ margin: 0; font-size: 12pt; line-height: 1.6; text-align: justify; }}
.sess-h {{ display: flex; align-items: center; gap: 6mm; background: var(--primary); color: #fff; padding: 6.5mm 9mm; margin: 0 0 6mm; }}
.sess-h .big {{ font: bold 46pt/1 var(--ui); color: var(--accent); }}
.sess-h .lbl {{ font: bold 9pt var(--ui); color: var(--light); letter-spacing: .8pt; }}
.sess-h h1 {{ font: bold 19pt/1.25 var(--disp); margin: 1mm 0 0; color: #fff; }}
.sess .blk {{ margin: 0 0 3.6mm; break-inside: avoid; }}
.sess .blk h2 {{ font: bold 13pt var(--disp); color: var(--primary); margin: 0 0 1.8mm; padding: 1.2mm 4mm; background: var(--wash);
  border-{"right" if rtl else "left"}: 1.8mm solid var(--accent); }}
.sess .blk ul {{ margin: 0; padding: 0; list-style: none; }}
.sess .blk li {{ padding: .9mm 0; border-bottom: 0.4pt dotted var(--rule); font-size: 11.8pt; line-height: 1.5; }}
.poster {{ position: relative; width: 210mm; height: 297mm; overflow: hidden; direction: ltr; }}
.poster .ptop, .poster .pb, .poster .pfoot {{ direction: rtl; }}
.poster .ptop {{ position: absolute; left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); top: calc(-1 * var(--bleed));
  height: calc(88mm + var(--bleed)); background: var(--primary); color: #fff; padding: calc(16mm + var(--bleed)) 14mm 0; }}
.poster .meta {{ font: bold 10.5pt var(--ui); color: var(--light); letter-spacing: .4px; margin-bottom: 4mm; }}
.poster h1 {{ font: bold 30pt/1.15 var(--disp); margin: 0 0 4mm; color: #fff; }}
.poster .sub {{ font: 13pt/1.4 var(--body); color: var(--light); }}
.poster .grid {{ position: absolute; left: 11mm; width: 188mm; top: 98mm; bottom: 40mm; display: flex;
  flex-direction: column; gap: 5.5mm; }}
.prow {{ display: flex; gap: 5.5mm; flex: 1; min-height: 0; }}
.prow .pb {{ flex: 1 1 0; min-width: 0; }}
.pb {{ position: relative; background: var(--tint1); padding: 5mm 6mm 4mm; overflow: hidden; box-sizing: border-box;
  border-{"right" if rtl else "left"}: 3.4mm solid var(--accent); }}
.pb.solid {{ background: var(--primary); color: #fff; }}
.pb.solid h3 {{ color: #fff; }}
.pb .no {{ display: inline-block; background: var(--accent); color: #fff; font: bold 13pt var(--ui); padding: 1mm 3.2mm; margin-bottom: 2.5mm; }}
.pb h3 {{ font: bold 14.5pt/1.2 var(--disp); color: var(--primary); margin: 0 0 2mm; }}
.pb p {{ margin: 0; font-size: 11pt; line-height: 1.55; text-align: justify; }}
.poster .pfoot {{ position: absolute; left: calc(-1 * var(--bleed)); right: calc(-1 * var(--bleed)); bottom: calc(-1 * var(--bleed));
  height: calc(30mm + var(--bleed)); background: var(--primary); color: #fff; text-align: center; padding-top: calc(9mm); }}
.poster .pfoot .l1 {{ font: 10.5pt var(--ui); color: var(--light); margin-bottom: 1.5mm; }}
.poster .pfoot .l2 {{ font: bold 12.5pt var(--ui); }}
"""


def labels_page(rtl: bool) -> str:
    return ""  # رقم الصفحة بيتحط في CSS نفسه عبر counter (انظر _page_css)


def _mix(a: str, b: str, t: float) -> str:
    pa = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    pb = [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "%02X%02X%02X" % tuple(int(round(x + (y - x) * t)) for x, y in zip(pa, pb))


def _doc(th, rtl: bool, lang: str, body: str, *, title: str = "", print_mode: bool = False,
         page_label=("Page", "of"), single: bool = False) -> str:
    direction = "rtl" if rtl else "ltr"
    # رقم الصفحة: counter(page) جوه الـ margin box بيتكتب في CSS، فنضيفه هنا بدل labels_page
    extra = (f"@page {{ @bottom-center {{ content: string(ftr) \"  ·  {page_label[0]} \" counter(page) \" {page_label[1]} \" counter(pages); }} }}"
             f"@page plain {{ @bottom-center {{ content: string(ftr) \"  ·  {page_label[0]} \" counter(page) \" {page_label[1]} \" counter(pages); }} }}")
    return (f'<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8">'
            f"<title>{esc(title)}</title><style>{css(th, rtl, print_mode=print_mode, single=single)}"
            f"{'' if single else extra}</style></head><body>{body}</body></html>")


# ================================================================ زخرفة SVG
def _deco_svg(th, *, with_watermark: bool = True) -> str:
    """مربعات ومعيّنات بالشريط تحت الشريط العلوي + علامة مائية كبيرة في المساحة الفاضية."""
    blocks, w = 14, 210 / 14
    rects = []
    for i in range(blocks):
        color = th.accent if i % 5 == 0 else (_mix(th.primary, th.veil, 0.55) if i % 4 else th.veil)
        rects.append(f'<rect x="{i * w:.2f}" y="66" width="{w + .1:.2f}" height="3" fill="#{color}"/>')
    motif = "".join(
        f'<rect x="{12 + i * 11}" y="{47 + (0 if i % 3 == 0 else 1.4)}" width="{6.2 if i % 3 == 0 else 3.8}" '
        f'height="{6.2 if i % 3 == 0 else 3.8}" fill="#{th.veil}" fill-opacity=".55" '
        f'transform="rotate({45 if i % 2 == 0 else 0} {12 + i * 11 + 3} {50})"/>' for i in range(6))
    wm = ""
    if with_watermark:
        wm = (f'<g fill="none" stroke="#{th.accent}" stroke-opacity=".16" stroke-width="2.4">'
              f'<rect x="108" y="150" width="62" height="62" transform="rotate(45 139 181)"/>'
              f'<rect x="125" y="168" width="40" height="40" transform="rotate(45 145 188)" stroke-opacity=".28"/></g>'
              f'<circle cx="190" cy="120" r="14" fill="#{th.accent}" fill-opacity=".12"/>')
    return f'<svg viewBox="0 0 210 297" xmlns="http://www.w3.org/2000/svg">{"".join(rects)}{motif}{wm}</svg>'


# ================================================================ الغلاف
def cover_block(res: ResearchResult, spec: ProjectSpec, th, rtl: bool) -> str:
    L = labels(spec.lang)
    names = L["by"].format(spec.names or ".............................."
                           ) if spec.names else L["by"].format("..............................")
    return (
        '<div class="cover">' + _deco_svg(th) +
        f'<div class="abs band"><div class="grade">{esc(L["grade"])}</div>'
        f'<div class="subj">{rich(L["subject"].format(subject_name(spec.subject, spec.lang)), rtl)}</div></div>'
        f'<div class="abs title-block"><div class="kind">{esc(L["research"])}</div><h1>{rich(res.title, rtl)}</h1>'
        '<div class="rule"></div></div>'
        '<div class="abs foot">'
        f'<div class="names"><div class="by">{rich(names, rtl)}</div><div class="sup">{esc(L["supervisor"])}</div></div>'
        f'<div class="bottom"><div class="year">{esc(L["year"].format(config.ACADEMIC_YEAR))}</div>'
        f'<div class="school">{esc(L["school"])}</div></div></div></div>'
    )


def _hdr(spec, L, kind: str) -> str:
    subj = L["subject"].format(subject_name(spec.subject, spec.lang))
    t = f"{subj}  ·  {kind}" if kind else subj
    f = L["by"].format(spec.names) if spec.names else ""
    return f'<div class="hdr" data-t={_attr(t)} data-f={_attr(f)}></div>'


def _attr(s: str) -> str:
    return '"' + esc(s) + '"'


def _page_labels(L) -> tuple[str, str]:
    return L["page"], L["page_of"]


# ================================================================ البحث
def _sources_compact(res, rtl) -> str:
    items = "".join(
        f'<li><div class="no">{i}</div><div><div class="tt">{rich(s.title, rtl)}</div>'
        f'<div class="url">{esc(s.url)}</div></div></li>' for i, s in enumerate(res.sources, 1))
    return f'<ul class="src">{items}</ul>'


def _domain(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url)
    return m.group(1).removeprefix("www.") if m else ""


def _sources_full(res, rtl, L) -> str:
    """صفحة المصادر الموثّقة (Pro Max): ترقيم، اسم المصدر، النطاق، الرابط كامل، وتاريخ الاطلاع."""
    today = date.today().isoformat()
    items = "".join(
        f'<li><div class="no">{i}</div><div><div class="tt">{rich(s.title, rtl)}</div>'
        f'<div class="meta">{esc(_domain(s.url))}  ·  {esc(today)}</div><div class="url">{esc(s.url)}</div></div></li>'
        for i, s in enumerate(res.sources, 1))
    intro = ("قائمة المراجع الكاملة المستخدمة في البحث (الاطلاع بتاريخ الطباعة):" if rtl
             else "Full reference list used in this research (accessed on the date shown):")
    return f'<p class="srcintro">{esc(intro)}</p><ul class="src">{items}</ul>'


def research_html(res: ResearchResult, spec: ProjectSpec, *, full_sources: bool = False, print_mode: bool = False) -> str:
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    parts = [cover_block(res, spec, th, rtl)]
    entries = [(f"sec{i}", s.title) for i, s in enumerate(res.sections, 1)]
    if res.sources:
        entries.append((f"sec{len(res.sections) + 1}", L["refs"]))
    toc = "".join(f'<a href="#{sid}"><span class="n">{i:02d}</span><span class="t">{rich(t, rtl)}</span></a>' for i, (sid, t) in enumerate(entries, 1))
    parts.append(f'<div class="toc">{_hdr(spec, L, L["research"])}<h1>{esc(L["toc"])}</h1>{toc}</div>')
    for i, s in enumerate(res.sections, 1):
        paras = _paras(s.body)
        out = [f'<section class="sec" id="sec{i}" data-n="{i:02d}">{_hdr(spec, L, L["research"])}<h1 class="h" data-n="{i:02d}"><span class="n">{i:02d}</span>'
               f'<span>{rich(s.title, rtl)}</span></h1>']
        if paras:
            from builders import _lead_split
            lead, rest = _lead_split(paras[0])
            if lead:
                out.append(f'<div class="callout"><div class="lab">{esc(L["key_idea"])}</div>'
                           f'<div class="tx">{rich(lead, rtl)}</div></div>')
                paras[0] = rest
        out += [f'<p class="b">{rich(p, rtl)}</p>' for p in paras if p]
        out.append("</section>")
        parts.append("".join(out))
    if res.sources:
        n = len(res.sections) + 1
        body = _sources_full(res, rtl, L) if full_sources else _sources_compact(res, rtl)
        parts.append(f'<section class="sec" id="sec{n}" data-n="{n:02d}">{_hdr(spec, L, L["research"])}<h1 class="h" data-n="{n:02d}"><span class="n">{n:02d}</span>'
                     f'<span>{esc(L["refs"])}</span></h1>{body}</section>')
    return _doc(th, rtl, spec.lang, "".join(parts), title=res.title, print_mode=print_mode, page_label=_page_labels(L))


def cover_html(res, spec, *, print_mode: bool = True) -> str:
    """الغلاف لوحده (للطباعة: bleed 3mm وعلامات قص)."""
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    return _doc(th, rtl, spec.lang, cover_block(res, spec, th, rtl), title=res.title, print_mode=print_mode,
                page_label=_page_labels(L), single=True)


# ================================================================ سكريبت / كبسولة / جلسات / بوستر
def _mast(title, sub, chip, rtl) -> str:
    chip_html = f'<div class="chip">{esc(chip)}</div>' if chip else ""
    return f'<div class="mast"><h1>{rich(title, rtl)}</h1><div class="sub">{rich(sub, rtl)}</div>{chip_html}</div>'


def script_html(res, spec) -> str:
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    cards = "".join(f'<div class="card"><div class="tick{" alt" if i % 2 == 0 else ""}"></div>'
                    f'<div class="in"><p>{rich(p, rtl)}</p></div></div>' for i, p in enumerate(_paras(res.script), 1))
    words = len(res.script.split())
    chip = L["duration"] if words > 160 else (f"≈ 45 ثانية · {words} كلمة" if rtl else f"≈ 45 s · {words} words")
    body = f'<div class="plain">{_hdr(spec, L, L["script"])}{_mast(L["script"], res.title, chip, rtl)}{cards}</div>'
    return _doc(th, rtl, spec.lang, body, title=L["script"], page_label=_page_labels(L))


def capsule_html(res, spec) -> str:
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    qa = "".join(f'<div class="qa"><div class="qn">{i}</div><div class="qb"><p class="q">{rich(x.q, rtl)}</p>'
                 f'<p class="a">{rich(x.a, rtl)}</p></div></div>' for i, x in enumerate(res.qa, 1))
    body = f'<div class="plain">{_hdr(spec, L, L["capsule"])}{_mast(L["capsule"], f"{res.title} — {subject_name(spec.subject, spec.lang)}", "", rtl)}{qa}</div>'
    return _doc(th, rtl, spec.lang, body, title=L["capsule"], page_label=_page_labels(L))


def session_html(res, spec, session) -> str:
    """session: study.Session (n, title, goal, topics, points, questions, plan)."""
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"

    def block(title, items, cls=""):
        if not items:
            return ""
        lis = "".join(f'<li class="{cls}">{rich(x, rtl)}</li>' for x in items)
        return f'<div class="blk"><h2>{esc(title)}</h2><ul>{lis}</ul></div>'

    from study import LABELS_AR as S
    head = (f'<div class="sess-h"><div class="big">{session.n:02d}</div><div><div class="lbl">{esc(S["session"])} {session.n} / 6</div>'
            f'<h1>{rich(session.title, rtl)}</h1></div></div>')
    body = ('<div class="plain sess">' + _hdr(spec, L, f'{S["session"]} {session.n}') + head +
            block(S["goal"], [session.goal]) + block(S["study"], session.topics) + block(S["points"], session.points) +
            block(S["test"], session.questions) + block(S["plan"], session.plan, "chk") + "</div>")
    return _doc(th, rtl, spec.lang, body, title=session.title, page_label=_page_labels(L))


def poster_html(res, spec, *, print_mode: bool = False) -> str:
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    poster = res.poster
    meta = L["subject"].format(subject_name(spec.subject, spec.lang)) + (f"  |  {spec.names}" if spec.names else "")
    cells = []
    for i, b in enumerate(poster.blocks[:6], 1):
        solid = " solid" if i in (1, 4) else ""
        cells.append(f'<div class="pb{solid}"><div class="no">{i:02d}</div><h3>{rich(b.heading, rtl)}</h3>'
                     f'<p>{rich(b.text, rtl)}</p></div>')
    rows = "".join('<div class="prow">' + "".join(cells[i:i + 2]) + "</div>" for i in range(0, len(cells), 2))
    foot2 = esc(spec.names) if spec.names else ""
    body = ('<div class="poster">' + _deco_poster(th) +
            f'<div class="ptop"><div class="meta">{rich(meta, rtl)}</div><h1>{rich(poster.title, rtl)}</h1>'
            f'<div class="sub">{rich(poster.subtitle, rtl)}</div></div>'
            f'<div class="grid">{rows}</div>'
            f'<div class="pfoot"><div class="l1">{esc(subject_name(spec.subject, spec.lang))}   |   '
            f'{esc(L["year"].format(config.ACADEMIC_YEAR))}</div><div class="l2">{foot2}</div></div></div>')
    return _doc(th, rtl, spec.lang, body, title=poster.title, print_mode=print_mode, page_label=_page_labels(L),
                single=True)


def _deco_poster(th) -> str:
    blocks, w = 14, 210 / 14
    rects = "".join(f'<rect x="{i * w:.2f}" y="88" width="{w + .1:.2f}" height="3.2" fill="#{th.accent if i % 4 == 0 else th.veil}"/>'
                    for i in range(blocks))
    return (f'<svg style="position:absolute;left:0;top:0;width:210mm;height:297mm" viewBox="0 0 210 297" '
            f'xmlns="http://www.w3.org/2000/svg">{rects}'
            f'<g fill="#{th.veil}" fill-opacity=".5"><rect x="170" y="14" width="18" height="18" transform="rotate(45 179 23)"/>'
            f'<rect x="190" y="46" width="9" height="9" transform="rotate(45 194 50)"/></g></svg>')


# ================================================================ التحويل
def render_pdf(html_text: str, path: Path) -> Path:
    """HTML → PDF (متزامن: شغّله في thread). بيرمي RendererUnavailable لو WeasyPrint أو pango ناقصين."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as e:  # OSError: مكتبات pango/cairo ناقصة
        raise RendererUnavailable(f"WeasyPrint is not available: {e}") from e
    HTML(string=html_text).write_pdf(str(path))
    return path


def renderer_available() -> bool:
    try:
        import weasyprint  # noqa: F401
        return True
    except (ImportError, OSError):
        return False
