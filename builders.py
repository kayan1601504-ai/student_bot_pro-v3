"""بناء الملفات: Word / PowerPoint / بوستر / PDF — كلها بدعم كامل للعربي (RTL).

نظام التصميم (Design system)
---------------------------
* لكل ثيم لوحة ألوان واحدة: primary (العنوان الغامق)، accent (لون الحركة)،
  tint1/tint2 (خلفيات فاتحة)، ink (لون النص)، paper (الورق)، muted (الشرح الصغير).
* مقياس خطوط واحد (TypeScale) مستخدم في كل الملفات: غلاف / H1 / H2 / نص / تعليق / مراجع.
* هوامش 2.5 سم، تباعد أسطر 1.5، نص عربي مضبوط (justify) ومتجه لليمين (bidi).
* كل الزخرفة مرسومة بأشكال OOXML أو خلايا ملوّنة — مفيش صور ولا ملفات خارجية.
"""
import asyncio
import logging
import math
import re
import shlex
import zipfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn as pqn
from pptx.util import Inches, Pt as PPt

import config
from i18n import LOCALES, labels, subject_name
from models import ProjectSpec, ResearchResult

log = logging.getLogger(__name__)

# ================================================================ الخطوط
# كلها جوه صورة Docker (fonts-noto-core) — مفيش تحميل ولا تراخيص.
# Noto Kufi Arabic = عناوين، Noto Naskh Arabic = نص، Noto Sans Arabic = تسميات صغيرة.
FONT_DISPLAY = "Noto Kufi Arabic"
FONT_BODY = "Noto Naskh Arabic"
FONT_UI = "Noto Sans Arabic"
FONT_LATIN = "Liberation Sans"
FONT_LATIN_BODY = "Liberation Serif"
FONT = FONT_BODY  # للتوافق مع الكود القديم
GREY = "6C6C70"
LRM = "\u200e"  # علامة اتجاه: بتحمي "2026 / 2027" و"3 / 11" من الانقلاب جوه نص عربي


def _ltr(text: str) -> str:
    """بيلف الأرقام واللوجو اللاتيني بعلامة LTR عشان تترسم بترتيبها الصح."""
    return f"{LRM}{text}{LRM}"


def fonts_for(lang: str) -> tuple[str, str]:
    """(خط العناوين، خط النص) حسب لغة البحث."""
    if lang == "ar":
        return FONT_DISPLAY, FONT_BODY
    return FONT_LATIN, FONT_LATIN_BODY


# ================================================================ الألوان
def _hex(color: str) -> str:
    return color.lstrip("#").upper()


def _parts(color: str) -> tuple[int, int, int]:
    h = _hex(color)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    """خلط لونين: t=0 يرجّع a، t=1 يرجّع b."""
    pa, pb = _parts(a), _parts(b)
    return "%02X%02X%02X" % tuple(int(round(x + (y - x) * t)) for x, y in zip(pa, pb))


def _shade(color: str, amount: float) -> str:
    """amount سالب بيغمّق اللون، موجب بيفتّحه."""
    return _mix(color, "000000" if amount < 0 else "FFFFFF", abs(amount))


@dataclass(frozen=True)
class Theme:
    name: str
    primary: str
    accent: str
    light: str  # نص فاتح على الخلفية الغامقة
    tint1: str  # خلفيات مربعات/صناديق
    tint2: str
    ink: str = "1D1D1F"  # لون نص المتن
    muted: str = "6C6C70"  # شرح صغير / تذييل
    rule: str = "DCDCE0"  # خطوط رفيعة
    deep: str = ""  # درجة أغمق من primary (عمق)
    veil: str = ""  # درجة أفتح من primary (أشكال على الغامق)

    def __post_init__(self) -> None:
        if not self.deep:
            object.__setattr__(self, "deep", _shade(self.primary, -0.32))
        if not self.veil:
            object.__setattr__(self, "veil", _mix(self.primary, "FFFFFF", 0.2))


THEMES = {
    "navy": Theme("🔵 كحلي", "1F3A5F", "2A9D8F", "BFE8E2", "EEF3F8", "E4EDF4",
                  ink="1B2430", muted="5D6B78", rule="D6DFE7", deep="132842", veil="3D5A80"),
    "emerald": Theme("🟢 أخضر", "14532D", "B7791F", "F6E3B4", "ECF6EF", "FBF5E9",
                     ink="1B2A21", muted="5B6B60", rule="D7E4DB", deep="0C3A1F", veil="2F6B46"),
    "burgundy": Theme("🔴 نبيتي", "6B1D35", "C2703D", "F5D5C0", "F9EDF0", "FBF1EA",
                      ink="2A1A20", muted="6B555E", rule="E5D4DA", deep="4C1125", veil="8B3A52"),
}


def theme_of(spec) -> Theme:
    return THEMES.get(getattr(spec, "theme", "navy"), THEMES["navy"])


@dataclass(frozen=True)
class TypeScale:
    """مقياس الخطوط الواحد لكل الملفات (بالنقاط)."""
    cover_title: float = 34
    cover_meta: float = 11
    h1: float = 19
    h2: float = 14.5
    body: float = 13
    lead: float = 13.5
    caption: float = 9
    source: float = 10
    line: float = 1.5

    def steps(self) -> list[float]:
        return [self.cover_title, self.h1, self.h2, self.body, self.source, self.caption]


SCALE = TypeScale()

# ================================================================ مقاسات الصفحة
PAGE_W, PAGE_H = 21.0, 29.7
MARGIN = 2.5
COL_W = PAGE_W - 2 * MARGIN
TWIPS = 567  # twips في السنتيمتر


def _tw(cm: float) -> str:
    return str(int(round(cm * TWIPS)))


# ترتيب عناصر pPr حسب مخطط OOXML — أي عنصر بيتحط قبل اللي بعده
_PPR_AFTER_PBDR = (
    "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
    "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
    "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
    "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)
_PPR_AFTER_SHD = _PPR_AFTER_PBDR[1:]
_PPR_AFTER_BIDI = _PPR_AFTER_PBDR[9:]
_SZCS_AFTER = ("w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign",
               "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath")
_BCS_AFTER = ("w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike", "w:outline",
              "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish",
              "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz",
              "w:szCs") + _SZCS_AFTER
_BIDIVISUAL_AFTER = ("w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
                     "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
                     "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")


def _set_rfonts(rPr, family: str) -> None:
    """بيثبّت نفس الخط للاتيني والعربي (cs) — الخط العربي بيمشي بـ rFonts/cs."""
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rf.get(qn(attr)) is not None:
            del rf.attrib[qn(attr)]
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(attr), family)


def _cs_props(rPr, size_pt: float, bold: bool) -> None:
    """العربي بيستخدم szCs/bCs مش sz/b — لازم نظبطهم."""
    for tag in ("w:szCs", "w:bCs"):
        for el in rPr.findall(qn(tag)):
            rPr.remove(el)
    sz = OxmlElement("w:szCs")
    sz.set(qn("w:val"), str(int(round(size_pt * 2))))
    rPr.insert_element_before(sz, *_SZCS_AFTER)
    if bold:
        rPr.insert_element_before(OxmlElement("w:bCs"), *_BCS_AFTER)


def _bidi(par) -> None:
    pPr = par._p.get_or_add_pPr()
    if pPr.find(qn("w:bidi")) is None:
        pPr.insert_element_before(OxmlElement("w:bidi"), *_PPR_AFTER_BIDI)


def _ltr_par(par) -> None:
    """بيخلّي الفقرة LTR صريحة (w:bidi=0) — مهمة لأشكال مرسومة بإحداثيات."""
    pPr = par._p.get_or_add_pPr()
    old = pPr.find(qn("w:bidi"))
    if old is not None:
        pPr.remove(old)
    el = OxmlElement("w:bidi")
    el.set(qn("w:val"), "0")
    pPr.insert_element_before(el, *_PPR_AFTER_BIDI)


def _par_shade(par, fill: str) -> None:
    pPr = par._p.get_or_add_pPr()
    old = pPr.find(qn("w:shd"))
    if old is not None:
        pPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), _hex(fill))
    pPr.insert_element_before(shd, *_PPR_AFTER_SHD)


def _par_borders(par, **sides) -> None:
    """خط تحت/فوق/يمين/شمال الفقرة. sides: bottom=("COLOR", sz, space)."""
    pPr = par._p.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None:
        pBdr = OxmlElement("w:pBdr")
        pPr.insert_element_before(pBdr, *_PPR_AFTER_PBDR)
    for side in ("top", "left", "bottom", "right"):
        if side not in sides:
            continue
        color, sz, space = sides[side]
        old = pBdr.find(qn(f"w:{side}"))
        if old is not None:
            pBdr.remove(old)
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:space"), str(space))
        el.set(qn("w:color"), _hex(color))
        pBdr.append(el)
    order = ["top", "left", "bottom", "right"]
    kids = [k for k in pBdr if k.tag != qn("w:pBdr")]
    for kid in sorted(kids, key=lambda k: order.index(k.tag.split("}")[1])):
        pBdr.remove(kid)
        pBdr.append(kid)


# ================================================================ أدوات Word
EMU_CM = 360000


def _run(par, text, size=None, bold=False, color=None, font=None, rtl=False, spacing=None):
    r = par.add_run(text)
    if size:
        r.font.size = Pt(size)
    r.font.bold = bold
    if color:
        r.font.color.rgb = RGBColor.from_string(_hex(color))
    rPr = r._r.get_or_add_rPr()
    if font:
        _set_rfonts(rPr, font)
    if size:
        _cs_props(rPr, size, bold)
    if rtl and re.search(r"[\u0600-\u06FF]", text):
        r.font.rtl = True
    if spacing:  # تباعد حروف (بالحروف العشرية) — للعناوين الصغيرة
        el = OxmlElement("w:spacing")
        el.set(qn("w:val"), str(int(spacing * 20)))
        rPr.insert_element_before(el, *_SZCS_AFTER)
    return r


def _p(container, text="", *, size=None, bold=False, color=None, font=None, align=None,
       before=0.0, after=0.0, line=None, rtl=True, justify=False, keep=False,
       indent=None, right_indent=None, first=None, spacing=None):
    """فقرة جاهزة: اتجاه، محاذاة، مسافات، وخطوط — كلها في مكان واحد."""
    pars = getattr(container, "paragraphs", None) or []
    reuse = (len(pars) == 1 and not pars[0].text.strip() and not pars[0].runs
             and pars[0]._p.find(qn("w:pPr")) is None)
    par = pars[0] if reuse else container.add_paragraph()
    pf = par.paragraph_format
    pf.space_before, pf.space_after = Pt(before), Pt(after)
    if line:
        pf.line_spacing = line
    if indent is not None:
        pf.left_indent = Cm(indent)
    if right_indent is not None:
        pf.right_indent = Cm(right_indent)
    if first is not None:
        pf.first_line_indent = Cm(first)
    if keep:
        pf.keep_with_next = True
    if align is not None:
        par.alignment = align
    elif justify:
        par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    elif rtl:
        par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if rtl:
        _bidi(par)
    if text:
        _run(par, text, size, bold, color, font, rtl=rtl, spacing=spacing)
    return par
def _spacer(container, pt: float) -> None:
    par = container.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.line_spacing = Pt(pt)
    _run(par, "", 1)


def _field(par, instr: str, cached: str = "1", size=None, color=None, font=None, bold=False):
    """حقل Word (رقم صفحة / إحالة لعلامة) — LibreOffice وWord بيحسبوه عند الفتح/التصدير."""
    run = _run(par, cached, size, bold, color, font)
    r = run._r
    r.getparent().remove(r)
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), f" {instr} ")
    fld.set(qn("w:dirty"), "true")
    fld.append(r)
    par._p.append(fld)


def _bookmark(par, name: str, bid: int) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bid))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bid))
    p = par._p
    p.insert(1 if p.find(qn("w:pPr")) is not None else 0, start)
    p.append(end)


def _watermark(container, theme, x0: float, y0: float, size: float) -> None:
    """معيّنات كبيرة باهتة كعلامة مائية — أشكال OOXML شفافة، مفيش صور."""
    par = container.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.line_spacing = Pt(1)
    par.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _ltr_par(par)
    _shape(par, x0, y0, size, size, theme.accent, prst="diamond", rid=950, alpha=8000)
    _shape(par, x0 + size * 0.42, y0 + size * 0.42, size * 0.62, size * 0.62, theme.primary,
           prst="diamond", rid=951, alpha=7000)


def _table(container, rows: int, cols: int, widths: list[float], *, rtl: bool = False,
           indent: float = 0.0, margins=(0.0, 0.0, 0.0, 0.0)):
    """جدول بدون حدود، بعرض ثابت وهوامش داخلية محددة (بالسنتيمتر)."""
    try:
        t = container.add_table(rows=rows, cols=cols)
    except TypeError:  # الهيدر/الفوتر بيطلب عرض مع عدد الصفوف
        t = container.add_table(rows=rows, cols=cols, width=Cm(sum(widths)))
    t.autofit = False
    tblPr = t._tbl.tblPr
    for tag in ("w:tblStyle", "w:tblW", "w:jc", "w:tblInd", "w:tblBorders", "w:tblLayout",
                "w:tblCellMar", "w:tblLook", "w:bidiVisual"):
        el = tblPr.find(qn(tag))
        if el is not None:
            tblPr.remove(el)

    def add(tag: str, **attrs: str):
        el = OxmlElement(tag)
        for key, val in attrs.items():
            el.set(qn(f"w:{key}"), val)
        tblPr.append(el)
        return el

    if rtl:
        add("w:bidiVisual")
    add("w:tblW", w=_tw(sum(widths)), type="dxa")
    add("w:jc", val="right" if rtl else "left")
    add("w:tblInd", w=_tw(indent), type="dxa")
    borders = add("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "none")
        el.set(qn("w:sz"), "0")
        el.set(qn("w:space"), "0")
        borders.append(el)
    add("w:tblLayout", type="fixed")
    cellmar = add("w:tblCellMar")
    top, left, bottom, right = margins
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), _tw(val))
        el.set(qn("w:type"), "dxa")
        cellmar.append(el)

    grid = t._tbl.tblGrid
    for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), _tw(widths[i]))
    for row in t.rows:
        for i, cell in enumerate(row.cells):
            cell.width = Cm(widths[i])
    return t


def _row_h(row, cm: float, rule: str = "atLeast") -> None:
    row.height = Cm(cm)
    row.height_rule = {"exact": WD_ROW_HEIGHT_RULE.EXACTLY,
                       "atLeast": WD_ROW_HEIGHT_RULE.AT_LEAST}[rule]


def _cell_bg(cell, fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    old = tcPr.find(qn("w:shd"))
    if old is not None:
        tcPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), _hex(fill))
    tcPr.append(shd)


def _cell_borders(cell, **sides) -> None:
    """sides: right=("COLOR", sz)."""
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = tcPr.find(qn("w:tcBorders"))
    if tcBorders is None:
        tcBorders = OxmlElement("w:tcBorders")
        tcPr.append(tcBorders)
    for side, (color, sz) in sides.items():
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), _hex(color))
        tcBorders.append(el)


def _cell_margins(cell, top=0.0, left=0.0, bottom=0.0, right=0.0) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    old = tcPr.find(qn("w:tcMar"))
    if old is not None:
        tcPr.remove(old)
    mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), _tw(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tcPr.append(mar)


def _cell_valign(cell, val: str = "top") -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    el = OxmlElement("w:vAlign")
    el.set(qn("w:val"), val)
    tcPr.append(el)


def _shape(par, x_cm: float, y_cm: float, w_cm: float, h_cm: float, color: str,
           prst: str = "rect", rid: int = 1, behind: bool = False, alpha: int | None = None,
           line: str | None = None, anchor: str = "page") -> None:
    """شكل هندسي OOXML (مستطيل/معيّن/دايرة) فوق الصفحة — بديل الصور."""
    fill = (f'<a:solidFill><a:srgbClr val="{_hex(color)}">'
            f'<a:alpha val="{alpha}"/></a:srgbClr></a:solidFill>') if alpha else \
        f'<a:solidFill><a:srgbClr val="{_hex(color)}"/></a:solidFill>'
    ln = (f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{_hex(line)}"/></a:solidFill></a:ln>'
          if line else '<a:ln><a:noFill/></a:ln>')
    x, y, cx, cy = (int(v * EMU_CM) for v in (x_cm, y_cm, w_cm, h_cm))
    body = (
        f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="2" '
        f'behindDoc="{1 if behind else 0}" locked="0" layoutInCell="1" allowOverlap="1">'
        f'<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="{anchor}"><wp:posOffset>{x}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="{anchor}"><wp:posOffset>{y}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'<wp:wrapNone/><wp:docPr id="{rid}" name="shape{rid}"/>'
        f'<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f'<wps:wsp><wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="{prst}"><a:avLst/></a:prstGeom>{fill}{ln}</wps:spPr><wps:bodyPr/>'
        f'</wps:wsp></a:graphicData></a:graphic></wp:anchor>'
    )
    decls = nsdecls("w", "a", "wp", "r") + ' xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
    par._p.append(parse_xml(f"<w:r {decls}><w:drawing>{body}</w:drawing></w:r>"))


def _deco(container, theme, strip_y: float, motif_y: float | None = None, motif_x: float = 1.0,
          motif_n: int = 6, blocks: int = 14) -> None:
    """زخرفة الغلاف/البوستر: شريط مربعات + معيّنات — كلها أشكال OOXML، مفيش صور.

    بتترسم في فقرة مستقلة برّه الجداول عشان الإحداثيات تتحسب من حافة الصفحة
    بنفس الشكل في Word وLibreOffice.
    """
    par = container.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.line_spacing = Pt(1)
    par.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _ltr_par(par)  # فقرة LTR: إحداثيات الأشكال بتتحسب من يسار الصفحة في Word وLibreOffice
    w = PAGE_W / blocks
    for i in range(blocks):
        color = theme.accent if i % 5 == 0 else (
            _mix(theme.primary, theme.veil, 0.55) if i % 4 else theme.veil)
        _shape(par, i * w, strip_y, w + 0.02, 0.3, color, rid=300 + i)
    if motif_y is not None:
        for i in range(motif_n):
            big = i % 3 == 0
            size = 0.62 if big else 0.38
            _shape(par, motif_x + i * 1.05, motif_y + (0 if big else 0.14), size, size, theme.veil,
                   prst="diamond" if i % 2 == 0 else "rect", rid=400 + i, alpha=48000)

# ================================================================ إعداد المستند
def _style_font(style, family: str, size: float, bold: bool = False, color: str | None = None,
                rtl: bool = True) -> None:
    f = style.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = False
    if color:
        f.color.rgb = RGBColor.from_string(_hex(color))
    rPr = style.element.get_or_add_rPr()
    _set_rfonts(rPr, family)
    _cs_props(rPr, size, bold)
    if rtl:
        pPr = style.element.get_or_add_pPr()
        if pPr.find(qn("w:bidi")) is None:
            pPr.insert_element_before(OxmlElement("w:bidi"), *_PPR_AFTER_BIDI)


def _tight(par) -> None:
    """فقرة صغيرة جداً — بتشيل الفراغ الزايد في الهيدر/الفوتر."""
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.line_spacing = Pt(1)
    _run(par, "", 1)


def _styles(doc, spec, display: str, body: str) -> None:
    rtl = spec.lang == "ar"
    th = theme_of(spec)
    normal = doc.styles["Normal"]
    _style_font(normal, body, SCALE.body, rtl=rtl)
    pf = normal.paragraph_format
    pf.line_spacing = SCALE.line
    pf.space_before, pf.space_after = Pt(0), Pt(0)
    pf.alignment = WD_ALIGN_PARAGRAPH.RIGHT if rtl else WD_ALIGN_PARAGRAPH.LEFT
    rPr = normal.element.get_or_add_rPr()
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), LOCALES.get(spec.lang, "en-US"))
    lang.set(qn("w:bidi"), "ar-EG")
    rPr.insert_element_before(lang, "w:eastAsianLayout", "w:specVanish", "w:oMath")

    _style_font(doc.styles["Heading 1"], display, SCALE.h1, True, th.primary, rtl)
    _style_font(doc.styles["Heading 2"], display, SCALE.h2, True, th.accent, rtl)
    for name, before, after in (("Heading 1", 18, 10), ("Heading 2", 14, 6)):
        hpf = doc.styles[name].paragraph_format
        hpf.space_before, hpf.space_after = Pt(before), Pt(after)
        hpf.keep_with_next = True
        hpf.line_spacing = 1.15


def _page(sec, *, top=MARGIN, bottom=MARGIN, left=MARGIN, right=MARGIN,
          header=1.2, footer=1.1) -> None:
    sec.page_width, sec.page_height = Cm(PAGE_W), Cm(PAGE_H)
    sec.top_margin, sec.bottom_margin = Cm(top), Cm(bottom)
    sec.left_margin, sec.right_margin = Cm(left), Cm(right)
    sec.header_distance, sec.footer_distance = Cm(header), Cm(footer)


def _chrome(sec, spec, kind: str, page_numbers: bool = True) -> None:
    """هيدر: المادة + نوع الملف، وخط رفيع. فوتر: الاسم + رقم الصفحة.

    فقرة واحدة في كل واحد (من غير جداول) عشان المحاذاة تطلع زي ما هي في Word وLibreOffice.
    """
    L, th = labels(spec.lang), theme_of(spec)
    rtl = spec.lang == "ar"
    ui = FONT_UI if rtl else FONT_LATIN
    align = WD_ALIGN_PARAGRAPH.CENTER

    sec.header.is_linked_to_previous = False
    hdr = sec.header
    hpar = hdr.paragraphs[0]
    _tight(hpar)
    hpar = hdr.add_paragraph()
    hpar.paragraph_format.space_before = Pt(0)
    hpar.paragraph_format.space_after = Pt(4)
    hpar.alignment = align
    if rtl:
        _bidi(hpar)
    _run(hpar, L["subject"].format(subject_name(spec.subject, spec.lang)), 8.5, False, th.muted, ui, rtl=rtl)
    if kind:
        _run(hpar, "   ·   ", 8.5, False, th.rule, ui, rtl=rtl)
        _run(hpar, kind, 8.5, True, th.accent, ui, rtl=rtl)
    _par_borders(hpar, bottom=(th.rule, 6, 4))
    # تبويب لوني على حرف الصفحة اليمين — بيتكرر في كل صفحة من الهيدر
    tab = hdr.add_paragraph()
    _tight(tab)
    tab.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _ltr_par(tab)  # LTR عشان الإحداثيات تتحسب من يسار الصفحة، فالتبويب يقع على اليمين
    _shape(tab, PAGE_W - 0.9, 0, 0.9, PAGE_H, th.accent, rid=900, behind=True)
    _shape(tab, PAGE_W - 0.9, 0, 0.9, 8.5, th.primary, rid=901, behind=True)
    _shape(tab, PAGE_W - 0.9, 8.5, 0.9, 0.12, "FFFFFF", rid=902, behind=True, alpha=60000)

    sec.footer.is_linked_to_previous = False
    ftr = sec.footer
    fpar = ftr.paragraphs[0]
    _tight(fpar)
    fpar = ftr.add_paragraph()
    fpar.paragraph_format.space_before = Pt(4)
    fpar.paragraph_format.space_after = Pt(0)
    fpar.alignment = align
    if rtl:
        _bidi(fpar)
    if spec.names:
        _run(fpar, L["by"].format(spec.names), 8, False, th.muted, ui, rtl=rtl)
        _run(fpar, "   ·   ", 8, False, th.rule, ui, rtl=rtl)
    if page_numbers:
        _run(fpar, L["page"] + " ", 8.5, False, th.muted, ui, rtl=rtl)
        _field(fpar, "PAGE", "2", 8.5, th.primary, ui, bold=True)
        _run(fpar, " " + L["page_of"] + " ", 8.5, False, th.muted, ui, rtl=rtl)
        _field(fpar, "NUMPAGES", "2", 8.5, th.muted, ui)
    _par_borders(fpar, top=(th.rule, 6, 4))

def _new_doc(spec: ProjectSpec, *, kind: str = "", chrome: bool = True,
             page_numbers: bool = True) -> Document:
    doc = Document()
    display, body = fonts_for(spec.lang)
    _styles(doc, spec, display, body)
    sec = doc.sections[0]
    _page(sec)
    if chrome:
        _chrome(sec, spec, kind, page_numbers)
    return doc


def _update_fields(doc) -> None:
    """يخلّي Word يحدّث أرقام الصفحات والإحالات أول ما يفتح الملف."""
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        return
    el = OxmlElement("w:updateFields")
    el.set(qn("w:val"), "true")
    compat = settings.find(qn("w:compat"))
    if compat is not None:
        settings.insert(list(settings).index(compat), el)
    else:
        settings.append(el)


def _mark_rtl(doc) -> None:
    """بيعلّم كل النصوص العربية RTL عشان Word يظبط الترقيم والأقواس."""
    paragraphs = list(doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs += list(cell.paragraphs)
    for p in paragraphs:
        for r in p.runs:
            if re.search(r"[\u0600-\u06FF]", r.text):
                r.font.rtl = True


def _save(doc, spec: ProjectSpec, path: Path) -> Path:
    _update_fields(doc)
    if spec.lang == "ar":
        _mark_rtl(doc)
    doc.save(path)
    return path


# ================================================================ الغلاف
def _cover(doc, spec: ProjectSpec, res: ResearchResult) -> None:
    L, th = labels(spec.lang), theme_of(spec)
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    ui = FONT_UI if rtl else FONT_LATIN
    sec = doc.sections[0]
    _page(sec, top=0, bottom=9.7, left=0, right=0, header=0, footer=0)

    # 1) شريط علوي بعرض الصفحة + شريط زخرفي مرسوم بأشكال
    band = _table(doc, 1, 1, [PAGE_W])
    _row_h(band.rows[0], 6.4, "exact")
    top = band.cell(0, 0)
    _cell_bg(top, th.primary)
    _cell_margins(top, top=1.7, left=MARGIN, right=MARGIN, bottom=0.4)
    _p(top, L["grade"], size=SCALE.cover_meta - 0.5, color=th.light, font=ui, rtl=rtl,
       spacing=0.4, after=7)
    _p(top, L["subject"].format(subject_name(spec.subject, spec.lang)), size=SCALE.cover_meta + 3,
       bold=True, color="FFFFFF", font=display, rtl=rtl)
    _deco(doc, th, strip_y=6.4, motif_y=4.35, motif_x=0.9)
    # علامة مائية هندسية كبيرة في المساحة الفاضية (شكل OOXML شفاف)
    _watermark(doc, th, 0.9, 13.4, 7.6)

    # 2) كتلة العنوان
    _p(doc, L["research"], size=SCALE.cover_meta, bold=True, color=th.accent, font=ui, rtl=rtl,
       indent=MARGIN, right_indent=MARGIN, before=40, after=6, spacing=1.2)
    _p(doc, res.title, size=SCALE.cover_title + 9, bold=True, color=th.primary, font=display, rtl=rtl,
       indent=MARGIN, right_indent=MARGIN, line=1.06, after=12)
    _spacer(doc, 6)
    rule = _table(doc, 1, 4, [MARGIN, 4.6, COL_W - 4.6, MARGIN], rtl=rtl)
    _row_h(rule.rows[0], 0.2, "exact")
    _cell_bg(rule.cell(0, 1), th.accent)
    for i in (0, 2, 3):
        _tight(rule.cell(0, i).paragraphs[0])
    # 3) لوحة الأسماء + الشريط السفلي في الفوتر: ثابتين فوق بعض مهما كان طول العنوان
    sec.footer.is_linked_to_previous = False
    ftr = sec.footer
    _tight(ftr.paragraphs[0])
    fband = _table(ftr, 3, 4, [MARGIN, 0.16, COL_W - 0.16, MARGIN], rtl=rtl)
    _row_h(fband.rows[0], 2.55, "exact")  # مسافة الفصل عن كتلة العنوان
    _row_h(fband.rows[1], 2.5, "atLeast")
    _row_h(fband.rows[2], 3.55, "exact")
    for i in range(4):
        _tight(fband.cell(0, i).paragraphs[0])
    strip = fband.cell(1, 1)
    _cell_bg(strip, th.accent)
    _tight(strip.paragraphs[0])
    cell = fband.cell(1, 2)
    _cell_bg(cell, th.tint1)
    _cell_margins(cell, top=0.55, left=0.9, bottom=0.55, right=0.9)
    _p(cell, L["by"].format(spec.names or ".............................."),
       size=SCALE.body + 1, bold=True, color=th.ink, font=body, rtl=rtl, after=4)
    _p(cell, L["supervisor"], size=SCALE.caption + 1, color=th.muted, font=body, rtl=rtl)
    for i in (0, 1, 3):
        _tight(fband.cell(1, i).paragraphs[0])
    fcell = fband.cell(2, 0)
    for i in range(1, 4):
        fcell = fcell.merge(fband.cell(2, i))
    _cell_bg(fcell, th.primary)
    _cell_margins(fcell, top=0.5, left=MARGIN, right=MARGIN, bottom=0.3)
    _cell_valign(fcell, "center")
    _p(fcell, L["year"].format(_ltr(config.ACADEMIC_YEAR)), size=SCALE.cover_meta, bold=True,
       color="FFFFFF", font=ui, rtl=rtl, after=5)
    _p(fcell, L["school"], size=SCALE.cover_meta - 0.5, color=th.light, font=ui, rtl=rtl)
def _body_section(doc, spec: ProjectSpec, kind: str) -> None:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    _page(sec)
    _chrome(sec, spec, kind)


# ================================================================ المتن
def _heading(doc, spec, number: int, title: str, bid: int) -> None:
    """افتتاحية القسم: رقم كبير بلون الأكسنت والعنوان جانبه على شريط ملوّن."""
    th = theme_of(spec)
    display, _ = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    wash = _mix(th.accent, "FFFFFF", 0.82)
    par = _p(doc, "", before=16, after=14, line=1.0, keep=True)
    _par_shade(par, wash)
    _par_borders(par, right=(th.accent, 48, 10), top=(wash, 6, 8), bottom=(wash, 6, 8))
    _run(par, f"{number:02d}", 50, True, th.accent, FONT_UI if rtl else FONT_LATIN, rtl=rtl)
    _run(par, "  ", 24, False, th.primary, display, rtl=rtl)
    _run(par, title, 24, True, th.primary, display, rtl=rtl)
    _bookmark(par, f"sec{number}", bid)
def _callout(doc, spec, label: str, text: str) -> None:
    th = theme_of(spec)
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    box = _table(doc, 1, 2, [0.16, COL_W - 0.16], rtl=rtl)
    strip = box.cell(0, 0)
    _cell_bg(strip, th.accent)
    _tight(strip.paragraphs[0])
    cell = box.cell(0, 1)
    _cell_bg(cell, th.tint1)
    _cell_margins(cell, top=0.45, left=0.75, bottom=0.45, right=0.75)
    _p(cell, label, size=SCALE.caption - 0.5, bold=True, color=th.accent,
       font=FONT_UI if rtl else FONT_LATIN, rtl=rtl, after=4, spacing=0.6)
    _p(cell, text, size=SCALE.lead, bold=True, color=th.primary, font=display, rtl=rtl, line=1.35)
    _spacer(doc, 8)
def _lead_split(text: str) -> tuple[str | None, str]:
    """بيطلّع أول جملة (لو مناسبة كفكرة أساسية) والباقي."""
    m = re.match(r"^(.{45,190}?[.؟!])\s+(.+)$", text, re.S)
    if not m:
        return None, text
    return m.group(1).strip(), m.group(2).strip()


def _toc(doc, res: ResearchResult, spec: ProjectSpec, entries: list[tuple[str, str]]) -> None:
    L, th = labels(spec.lang), theme_of(spec)
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    ui = FONT_UI if rtl else FONT_LATIN
    _p(doc, L["toc"], size=SCALE.h1 + 2, bold=True, color=th.primary, font=display, rtl=rtl, after=4)
    _p(doc, "", after=14, line=1)
    _par_borders(doc.paragraphs[-1], bottom=(th.accent, 18, 1))
    for i, (name, title) in enumerate(entries, 1):
        par = _p(doc, "", before=7, after=7, line=1.3, rtl=rtl)
        par.paragraph_format.tab_stops.add_tab_stop(Cm(COL_W), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        _run(par, f"{i:02d}", SCALE.body - 1, True, th.accent, ui, rtl=rtl)
        _run(par, "   " + title, SCALE.body + 0.5, False, th.ink, body, rtl=rtl)
        _run(par, "\t", SCALE.body, False, th.muted, body)
        _field(par, f"PAGEREF {name} \\h", "", SCALE.body - 0.5, th.primary, ui, bold=True)


def build_research_docx(res: ResearchResult, spec: ProjectSpec, path: Path) -> Path:
    L = labels(spec.lang)
    doc = _new_doc(spec, chrome=False)
    _cover(doc, spec, res)
    _body_section(doc, spec, L["research"])

    entries = [(f"sec{i}", s.title) for i, s in enumerate(res.sections, 1)]
    if res.sources:
        entries.append((f"sec{len(res.sections) + 1}", L["refs"]))
    _toc(doc, res, spec, entries)

    for i, section in enumerate(res.sections, 1):
        doc.add_page_break()
        _heading(doc, spec, i, section.title, bid=100 + i)
        paragraphs = [c.strip() for c in re.split(r"\n+", section.body) if c.strip()]
        if paragraphs:
            lead, rest = _lead_split(paragraphs[0])
            if lead and rest:
                _callout(doc, spec, L["key_idea"], lead)
                paragraphs[0] = rest
            elif lead:
                paragraphs[0] = rest
        for j, chunk in enumerate(paragraphs):
            _p(doc, chunk, size=SCALE.body, color=theme_of(spec).ink, font=fonts_for(spec.lang)[1],
               rtl=spec.lang == "ar", justify=True, line=SCALE.line, after=8,
               first=None if j == 0 else 0.7)

    if res.sources:
        doc.add_page_break()
        _heading(doc, spec, len(res.sections) + 1, L["refs"], bid=999)
        for i, src in enumerate(res.sources, 1):
            par = _p(doc, "", indent=0.9, first=-0.9, after=2, line=1.3, rtl=spec.lang == "ar")
            _run(par, f"{i}.  ", SCALE.source, True, theme_of(spec).accent,
                 FONT_UI if spec.lang == "ar" else FONT_LATIN, rtl=spec.lang == "ar")
            _run(par, src.title, SCALE.source, False, theme_of(spec).ink, fonts_for(spec.lang)[1],
                 rtl=spec.lang == "ar")
            _p(doc, src.url, size=SCALE.caption, color=theme_of(spec).muted,
               font=FONT_UI if spec.lang == "ar" else FONT_LATIN, rtl=spec.lang == "ar",
               indent=0.9, line=1.25, after=10)
    return _save(doc, spec, path)


# ================================================================ كبسولة المناقشة
def _masthead(doc, spec, title: str, subtitle: str, chip: str = "") -> None:
    th = theme_of(spec)
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    head = _table(doc, 1, 1, [COL_W])
    cell = head.cell(0, 0)
    _cell_bg(cell, th.primary)
    _cell_margins(cell, top=0.7, left=0.9, bottom=0.7, right=0.9)
    _p(cell, title, size=23, bold=True, color="FFFFFF", font=display, rtl=rtl, after=4, line=1.15)
    _p(cell, subtitle, size=SCALE.caption + 1.5, color=th.light, font=body, rtl=rtl, after=0)
    if chip:
        _p(cell, chip, size=SCALE.caption, bold=True, color=th.light,
           font=FONT_UI if rtl else FONT_LATIN, rtl=rtl, before=6, spacing=0.4)
    _spacer(doc, 14)


def build_capsule_docx(res: ResearchResult, spec: ProjectSpec, path: Path) -> Path:
    L, th = labels(spec.lang), theme_of(spec)
    doc = _new_doc(spec, kind=L["capsule"])
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    ui = FONT_UI if rtl else FONT_LATIN
    _masthead(doc, spec, L["capsule"], f"{res.title} — {subject_name(spec.subject, spec.lang)}")

    rows = max(1, len(res.qa))
    table = _table(doc, rows, 2, [1.3, COL_W - 1.3], rtl=rtl)
    for i, qa in enumerate(res.qa, 1):
        _row_h(table.rows[i - 1], 1.5, "atLeast")
        badge = table.cell(i - 1, 0)
        _cell_bg(badge, th.accent)
        _cell_margins(badge, top=0.3, left=0.15, bottom=0.2, right=0.15)
        _cell_valign(badge, "top")
        _p(badge, f"{i:02d}", size=SCALE.body + 1, bold=True, color="FFFFFF", font=ui,
           rtl=rtl, align=WD_ALIGN_PARAGRAPH.CENTER)
        cell = table.cell(i - 1, 1)
        _cell_margins(cell, top=0.1, left=0.6, bottom=0.45, right=0.1)
        _cell_borders(cell, bottom=(th.rule, 6))
        _p(cell, f"{L['q']}{i}.  {qa.q}", size=SCALE.body + 0.5, bold=True, color=th.primary,
           font=display, rtl=rtl, after=4, line=1.3)
        _p(cell, qa.a, size=SCALE.body - 0.5, color=th.ink, font=body, rtl=rtl,
           justify=True, line=1.45)
    return _save(doc, spec, path)


# ================================================================ سكريبت العرض
def build_script_docx(res: ResearchResult, spec: ProjectSpec, path: Path) -> Path:
    L, th = labels(spec.lang), theme_of(spec)
    doc = _new_doc(spec, kind=L["script"])
    body = fonts_for(spec.lang)[1]
    rtl = spec.lang == "ar"
    _masthead(doc, spec, L["script"], res.title, chip=L["duration"])

    paragraphs = [c.strip() for c in re.split(r"\n+", res.script) if c.strip()]
    for i, chunk in enumerate(paragraphs, 1):
        card = _table(doc, 1, 2, [0.35, COL_W - 0.35], rtl=rtl)
        tick = card.cell(0, 0)
        _cell_bg(tick, th.accent if i % 2 else th.primary)
        _tight(tick.paragraphs[0])
        cell = card.cell(0, 1)
        _cell_bg(cell, th.tint1)
        _cell_margins(cell, top=0.45, left=0.75, bottom=0.45, right=0.75)
        _p(cell, chunk, size=SCALE.body + 1, color=th.ink, font=body, rtl=rtl,
           justify=True, line=1.65)
        _spacer(doc, 9)
    return _save(doc, spec, path)


# ================================================================ البوستر
def build_poster_docx(res: ResearchResult, spec: ProjectSpec, path: Path) -> Path:
    poster = res.poster
    th = theme_of(spec)
    display, body = fonts_for(spec.lang)
    rtl = spec.lang == "ar"
    ui = FONT_UI if rtl else FONT_LATIN
    L = labels(spec.lang)
    doc = _new_doc(spec, chrome=False)
    sec = doc.sections[0]
    _page(sec, top=0, bottom=2.5, left=0, right=0, header=0, footer=0)

    band_h = 8.6
    band = _table(doc, 1, 1, [PAGE_W])
    _row_h(band.rows[0], band_h, "exact")
    top = band.cell(0, 0)
    _cell_bg(top, th.primary)
    _cell_margins(top, top=1.5, left=1.5, right=1.5, bottom=0.5)
    meta = f"{L['subject'].format(subject_name(spec.subject, spec.lang))}  |  {spec.names}" if spec.names \
        else L["subject"].format(subject_name(spec.subject, spec.lang))
    _p(top, meta, size=SCALE.caption + 1, bold=True, color=th.light, font=ui, rtl=rtl, after=10, spacing=0.5)
    _p(top, poster.title, size=25, bold=True, color="FFFFFF", font=display, rtl=rtl, line=1.12, after=8)
    if poster.subtitle:
        _p(top, poster.subtitle, size=SCALE.body + 1, color=th.light, font=body, rtl=rtl, line=1.3)
    _deco(doc, th, strip_y=band_h, motif_y=None)

    blocks = poster.blocks
    rows = max(1, math.ceil(len(blocks) / 2))
    gap, side, strip_w = 0.7, 1.1, 0.32
    block_w = (PAGE_W - 2 * side - gap - 2 * strip_w) / 2
    avail = PAGE_H - (band_h + 0.3) - 2.5 - 0.75 - (rows - 1) * gap
    row_h = max(3.2, avail / rows)
    _spacer(doc, 21)
    grid = _table(doc, rows, 5, [strip_w, block_w, gap, strip_w, block_w], indent=side, rtl=rtl)
    for idx, block in enumerate(blocks):
        r = idx // 2
        base = 0 if idx % 2 == 0 else 3
        _row_h(grid.rows[r], row_h, "atLeast")
        strip = grid.cell(r, base)
        _cell_bg(strip, th.accent)
        _tight(strip.paragraphs[0])
        cell = grid.cell(r, base + 1)
        _cell_bg(cell, th.tint1 if idx % 3 else th.tint2)
        _cell_margins(cell, top=0.55, left=0.7, bottom=0.5, right=0.7)
        _cell_valign(cell, "top")
        badge = _table(cell, 1, 1, [1.5])
        _row_h(badge.rows[0], 1.1, "exact")
        bcell = badge.cell(0, 0)
        _cell_bg(bcell, th.accent)
        _cell_margins(bcell, top=0.05, left=0.1, bottom=0.05, right=0.1)
        _cell_valign(bcell, "center")
        _p(bcell, f"{idx + 1:02d}", size=SCALE.body + 3, bold=True, color="FFFFFF", font=ui,
           rtl=rtl, align=WD_ALIGN_PARAGRAPH.CENTER, line=1)
        _p(cell, block.heading, size=SCALE.body + 2.5, bold=True, color=th.primary, font=display,
           rtl=rtl, after=5, line=1.2)
        _p(cell, block.text, size=SCALE.body - 0.5, color=th.ink, font=body, rtl=rtl,
           justify=True, line=1.4)

    sec.footer.is_linked_to_previous = False
    ftr = sec.footer
    _tight(ftr.paragraphs[0])
    fband = _table(ftr, 1, 1, [PAGE_W])
    _row_h(fband.rows[0], 2.45, "exact")
    fcell = fband.cell(0, 0)
    _cell_bg(fcell, th.primary)
    _cell_margins(fcell, top=0.4, left=1.5, right=1.5, bottom=0.2)
    _cell_valign(fcell, "center")
    _p(fcell, f"{subject_name(spec.subject, spec.lang)}   |   {L['year'].format(_ltr(config.ACADEMIC_YEAR))}",
       size=SCALE.caption + 0.5, color=th.light, font=ui, rtl=rtl,
       align=WD_ALIGN_PARAGRAPH.CENTER, after=2)
    if spec.names:
        _p(fcell, spec.names, size=SCALE.caption, bold=True, color="FFFFFF", font=ui, rtl=rtl,
           align=WD_ALIGN_PARAGRAPH.CENTER)
    return _save(doc, spec, path)
# ================================================================ قراءة مسودة الطالب
def read_text_from_file(path: Path, limit: int = 12000) -> str:
    """نص مسودة الطالب من .docx أو .txt"""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        check_docx_archive(path)  # قبل أي فك ضغط
        text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    elif suffix in (".txt", ".md"):
        text = path.read_text(encoding="utf-8", errors="ignore")
    else:
        raise ValueError("unsupported file type")
    return text.strip()[:limit]


# .docx أرشيف ZIP، فملف 2 ميجا مضغوط ممكن يتفخم لميجات كتير وقت الفك.
MAX_DOCX_BYTES = 40 * 1024 * 1024  # أقصى حجم مسموح بعد الفك
MAX_DOCX_ENTRIES = 1500  # أقصى عدد ملفات جوه الأرشيف


def check_docx_archive(path: Path, max_uncompressed: int = MAX_DOCX_BYTES,
                       max_entries: int = MAX_DOCX_ENTRIES) -> None:
    """بيرفض الأرشيفات الضخمة أو المفخخة قبل ما python-docx يفكها. بيرمي ValueError بالسبب."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"not a valid .docx archive: {e}") from e
    if len(infos) > max_entries:
        raise ValueError(f"too many entries in .docx ({len(infos)} > {max_entries})")
    total = 0
    for info in infos:
        total += info.file_size
        if total > max_uncompressed:
            raise ValueError(f".docx unpacks to more than {max_uncompressed} bytes")


# ================================================================ PowerPoint
def _rgb(h: str) -> PRGB:
    return PRGB.from_string(_hex(h))


def _fmt(run, size: float, bold: bool, color: str, font: str, locale: str = "ar-EG") -> None:
    run.font.size = PPt(size)
    run.font.bold = bold
    run.font.color.rgb = _rgb(color)
    run.font.name = font
    rPr = run._r.get_or_add_rPr()
    rPr.set("lang", locale)
    latin = rPr.find(pqn("a:latin"))
    cs = rPr.makeelement(pqn("a:cs"), {"typeface": font})
    (latin.addnext(cs) if latin is not None else rPr.append(cs))


def _direction(paragraph, rtl: bool, align: str | None = None) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("rtl", "1" if rtl else "0")
    pPr.set("algn", align or ("r" if rtl else "l"))


def _bullet(paragraph, color: str, char: str = "▪", mar_l: int = 300000) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("marL", str(mar_l))
    pPr.set("indent", str(-mar_l))
    clr = pPr.makeelement(pqn("a:buClr"), {})
    srgb = pPr.makeelement(pqn("a:srgbClr"), {"val": _hex(color)})
    clr.append(srgb)
    pPr.append(clr)
    pPr.append(pPr.makeelement(pqn("a:buFont"), {"typeface": "Arial"}))
    pPr.append(pPr.makeelement(pqn("a:buChar"), {"char": char}))


def _rect(slide, x, y, w, h, color: str, shape=MSO_SHAPE.RECTANGLE, line: str | None = None):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.fill.solid()
    shp.fill.fore_color.rgb = _rgb(color)
    if line:
        shp.line.color.rgb = _rgb(line)
        shp.line.width = PPt(1.25)
    else:
        shp.line.fill.background()
    shp.shadow.inherit = False
    if shp.has_text_frame:
        shp.text_frame.text = ""
    return shp


def _text(slide, x, y, w, h, text, size, bold=False, color="1D1D1F", font=FONT_BODY,
          rtl=True, align=None, anchor=MSO_ANCHOR.TOP, line=None, locale="ar-EG",
          spacing_after=0.0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    _direction(p, rtl, align)
    if line:
        p.line_spacing = line
    p.space_after = PPt(spacing_after)
    r = p.add_run()
    r.text = text
    _fmt(r, size, bold, color, font, locale)
    return tb


def _text_height(texts, width_in: float, size: float, space_after: float = 0.0,
                 char: float = 0.52, lead: float = 1.42) -> float:
    """ارتفاع تقديري بالنقاط — بيستخدمه fit_size واختبارات الضمان."""
    usable = max(60.0, width_in * 72)
    per_line = max(6, int(usable / (size * char)))
    lines = sum(max(1, math.ceil(len(t) / per_line)) for t in texts)
    return lines * size * lead + space_after * max(0, len(texts) - 1)


def fit_size(texts, width_in: float, height_in: float, sizes=(23, 21, 19, 17.5, 16, 15),
             space_after: float = 14.0) -> float:
    """أكبر حجم خط يدخل في المساحة المتاحة من غير ما النص يطلع برّه الصندوق."""
    limit = height_in * 72
    for size in sizes:
        if _text_height(texts, width_in, size, space_after) <= limit:
            return size
    return sizes[-1]


def build_pptx(res: ResearchResult, spec: ProjectSpec, path: Path) -> Path:
    L, th = labels(spec.lang), theme_of(spec)
    rtl = spec.lang == "ar"
    display, body = fonts_for(spec.lang)
    locale = LOCALES.get(spec.lang, "ar-EG")
    prs = Presentation()
    W, H = 13.333, 7.5
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    blank = prs.slide_layouts[6]
    bar_w = 0.28
    bar_x = W - bar_w if rtl else 0.0
    x_text = 1.15 if rtl else 0.85
    w_text = (W - 0.95) - x_text  # النص بيقف قبل الشريط اللوني
    total = len(res.slides) + 3
    align = "r" if rtl else "l"

    # ---- غلاف
    s = prs.slides.add_slide(blank)
    _rect(s, 0, 0, W, H, th.primary)
    _rect(s, -1.1, 4.9, 5.2, 5.2, _mix(th.primary, th.veil, 0.45), shape=MSO_SHAPE.OVAL)
    _rect(s, 1.7, 0.9, 1.5, 1.5, _mix(th.primary, th.accent, 0.3), shape=MSO_SHAPE.DIAMOND)
    _rect(s, 3.6, 5.9, 0.9, 0.9, th.veil, shape=MSO_SHAPE.DIAMOND)
    bar = _rect(s, 4.6, 1.1, 0.16, 3.1, _mix(th.primary, th.accent, 0.55))
    bar.rotation = -28
    _rect(s, 5.1, 5.2, 0.42, 0.42, th.accent)
    _rect(s, bar_x, 0, bar_w, H, th.accent)
    _text(s, x_text + 2.4, 1.15, w_text - 2.4, 0.5, L["research"], 13, True, th.light, display,
          rtl, align, spacing_after=0)
    _text(s, x_text + 2.4, 1.75, w_text - 2.4, 2.5, res.title, 34, True, "FFFFFF", display, rtl,
          align, MSO_ANCHOR.BOTTOM, line=1.1)
    _rect(s, (W - 0.95) - 2.2, 4.55, 2.2, 0.055, th.accent)
    _text(s, x_text + 2.4, 4.75, w_text - 2.4, 0.6,
          L["subject"].format(subject_name(spec.subject, spec.lang)), 19, False, th.light, body,
          rtl, align)
    if spec.names:
        _text(s, x_text + 2.4, 5.4, w_text - 2.4, 0.5, L["by"].format(spec.names), 15, False,
              "FFFFFF", body, rtl, align)
    _text(s, x_text, 6.75, w_text, 0.4,
          f"{L['grade']}  ·  {L['year'].format(_ltr(config.ACADEMIC_YEAR))}", 10.5, False,
          _mix(th.primary, "FFFFFF", 0.62), FONT_UI if rtl else FONT_LATIN, rtl, align)

    # ---- شريحة فاصلة: محتوى العرض
    s = prs.slides.add_slide(blank)
    _rect(s, 0, 0, W, H, th.primary)
    _rect(s, bar_x, 0, bar_w, H, th.accent)
    _rect(s, -0.8, 3.4, 4.0, 4.0, _mix(th.primary, th.veil, 0.4), shape=MSO_SHAPE.OVAL)
    _text(s, x_text, 0.75, w_text, 0.9, L["agenda"], 30, True, "FFFFFF", display, rtl, align)
    _rect(s, (W - 0.95) - 1.9, 1.78, 1.9, 0.05, th.accent)
    titles = [sl.title for sl in res.slides]
    cols = 2 if len(titles) > 5 else 1
    per_col = math.ceil(len(titles) / cols)
    row_h = min(0.78, 4.4 / max(1, per_col))
    for idx, title in enumerate(titles):
        col, row = idx // per_col, idx % per_col
        col_w = (w_text - 0.5) / cols
        x = (W - 0.95) - col_w - col * (col_w + 0.5)
        y = 2.2 + row * row_h
        _text(s, x, y, 0.62, row_h, f"{idx + 1:02d}", 17, True, th.accent,
              FONT_UI if rtl else FONT_LATIN, rtl, "r" if rtl else "l", MSO_ANCHOR.MIDDLE)
        _text(s, x + (0.55 if rtl else 0), y, col_w - 0.55, row_h, title, 14.5, False, th.light,
              body, rtl, align, MSO_ANCHOR.MIDDLE)

    # ---- شرائح المحتوى
    for i, sl in enumerate(res.slides, 1):
        s = prs.slides.add_slide(blank)
        _rect(s, bar_x, 0, bar_w, H, th.accent)
        _rect(s, -1.9 if rtl else W - 3.3, 4.3, 5.2, 5.2, th.tint1, shape=MSO_SHAPE.OVAL)
        _rect(s, 0.0 if rtl else W - 1.75, 0.0, 1.75, 1.75, th.accent)
        _rect(s, 0, 7.2, W, 0.3, th.primary)
        _rect(s, 0 if rtl else W - 2.6, 7.2, 2.6, 0.3, th.accent)
        _rect(s, bar_x, 0, bar_w, H, th.accent)
        ghost_x = 0.3 if rtl else W - 1.3
        _text(s, 0.0 if rtl else W - 1.75, 0.0, 1.75, 1.75, f"{i:02d}", 36, True, "FFFFFF", FONT_LATIN,
              False, "ctr", MSO_ANCHOR.MIDDLE)
        title_size = fit_size([sl.title], w_text - 0.6, 1.2, sizes=(30, 27, 24, 22), space_after=0)
        _text(s, x_text, 0.5, w_text, 1.25, sl.title, title_size, True, th.primary, display,
              rtl, align, MSO_ANCHOR.BOTTOM, line=1.1)
        _rect(s, (W - 0.95) - 1.8, 1.88, 1.8, 0.05, th.accent)

        box_y, box_h = 2.4, 4.1  # ~1.2 سم تحت خط العنوان — نفس البداية في كل شريحة
        size = fit_size(sl.bullets, w_text - 0.15, box_h, sizes=(23, 21, 19, 17.5, 16, 15, 14))
        tb = s.shapes.add_textbox(Inches(x_text), Inches(box_y), Inches(w_text), Inches(box_h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP
        tf.margin_left = tf.margin_right = Inches(0.04)
        tf.margin_top = tf.margin_bottom = 0
        for j, item in enumerate(sl.bullets):
            p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            _direction(p, rtl, align)
            p.line_spacing = 1.35
            p.space_after = PPt(14)
            _bullet(p, th.accent)
            r = p.add_run()
            r.text = item
            _fmt(r, size, False, th.ink, body, locale)

        _rect(s, x_text, 6.72, w_text, 0.012, th.rule)
        _text(s, x_text, 6.8, w_text * 0.6, 0.35,
              subject_name(spec.subject, spec.lang), 9.5, False, th.muted,
              FONT_UI if rtl else FONT_LATIN, rtl, align)
        _text(s, (W - 0.95) - w_text * 0.3, 6.8, w_text * 0.3, 0.35, _ltr(f"{i + 2} / {total}"), 9.5,
              True, th.muted, FONT_UI if rtl else FONT_LATIN, rtl, "r" if rtl else "l")
        if sl.notes:
            s.notes_slide.notes_text_frame.text = sl.notes

    # ---- الخاتمة
    s = prs.slides.add_slide(blank)
    _rect(s, 0, 0, W, H, th.primary)
    _rect(s, bar_x, 0, bar_w, H, th.accent)
    _rect(s, W / 2 - 2.6, -1.6, 5.2, 5.2, _mix(th.primary, th.veil, 0.4), shape=MSO_SHAPE.OVAL)
    _text(s, 1.0, 2.5, W - 2.0, 1.3, L["thanks"], 40, True, "FFFFFF", display, rtl, "ctr",
          MSO_ANCHOR.BOTTOM)
    _rect(s, W / 2 - 1.1, 4.0, 2.2, 0.05, th.accent)
    _text(s, 1.0, 4.25, W - 2.0, 0.8, L["questions"], 24, False, th.light, body, rtl, "ctr")
    if spec.names:
        _text(s, 1.0, 6.4, W - 2.0, 0.4, spec.names, 12, False, _mix(th.primary, "FFFFFF", 0.6),
              FONT_UI if rtl else FONT_LATIN, rtl, "ctr")

    prs.save(path)
    return path


# ================================================================ PDF
_pdf_lock = asyncio.Lock()
PDF_TIMEOUT = 180  # أقصى ثواني لتحويل الملف


async def to_pdf(path: Path, timeout: float = PDF_TIMEOUT) -> Path | None:
    """بيحوّل Word → PDF بـ LibreOffice. لو مش موجود بيرجع None والبوت يكمل من غير PDF."""
    cmd = shlex.split(config.SOFFICE_CMD) + ["--headless", "--convert-to", "pdf", "--outdir", str(path.parent), str(path)]
    async with _pdf_lock:  # LibreOffice مابيشتغلش نسختين مع بعض بنفس البروفايل
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except FileNotFoundError:
            log.warning("LibreOffice not found (SOFFICE_CMD=%s) — skipping PDF", config.SOFFICE_CMD)
            return None
        try:
            await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()  # لازم نستنى العملية تخرج، وإلا تفضل zombie
            log.warning("PDF conversion timed out")
            return None
    pdf = path.with_suffix(".pdf")
    return pdf if pdf.exists() else None


# ================================================================ تجميع
def build_all(res: ResearchResult, spec: ProjectSpec, outdir: Path, files: frozenset[str]) -> dict[str, Path]:
    """بيبني ملفات Office حسب الباقة (متزامن — شغّله في thread). الـ PDF بيتعمل بعدها."""
    outdir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {"docx": build_research_docx(res, spec, outdir / "research.docx")}
    if "capsule" in files:
        out["capsule"] = build_capsule_docx(res, spec, outdir / "discussion_capsule.docx")
    if "pptx" in files:
        out["pptx"] = build_pptx(res, spec, outdir / "presentation.pptx")
    if "script" in files:
        out["script"] = build_script_docx(res, spec, outdir / "presentation_script.docx")
    if "poster" in files and res.poster:
        out["poster"] = build_poster_docx(res, spec, outdir / "poster.docx")
    return out
