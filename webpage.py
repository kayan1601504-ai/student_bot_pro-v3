"""الموقع المصغّر: ملف site.html واحد (من غير أي طلب خارجي) + QR PNG بيوصله.

الموقع بيشتغل من ملف على الموبايل: غلاف ملوّن، ملخص الأقسام، المصادر، واختبار تفاعلي من أسئلة المناقشة.
مفيش استضافة ولا سيرفر — الطالب بيفتح الملف أو يمسح الـ QR لو الملف اتحط على لينك.
"""
import html
import logging
import struct
import zlib
from pathlib import Path

import config
from i18n import labels, subject_name
from models import ProjectSpec, ResearchResult

log = logging.getLogger(__name__)


def site_url(base: str, pid: int) -> str:
    """لينك الموقع: SITE_BASE_URL + رقم المشروع. فاضي = مفيش QR."""
    base = (base or "").strip().rstrip("/")
    return f"{base}/{pid}" if base else ""


def qr_png(text: str, path: Path, scale: int = 8, border: int = 4) -> Path:
    """QR كـ PNG من غير أي مكتبة صور: المصفوفة من qrcode، والـ PNG بنكتبه بإيدينا (zlib + struct)."""
    import qrcode  # استيراد متأخر: البوت يشتغل من غيره

    qr = qrcode.QRCode(border=border, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    m = qr.get_matrix()
    n = len(m)
    rows = []
    for r in m:  # كل صف بيتكرر scale مرة
        line = bytearray()
        for cell in r:
            line += (b"\x00" if cell else b"\xff") * scale
        rows.extend([bytes(line)] * scale)
    width = n * scale

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)  # فلتر 0 لكل صف
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, width, 8, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    path.write_bytes(png)
    return path


def _esc(s) -> str:
    return html.escape(str(s), quote=True)


def build_site(res: ResearchResult, spec: ProjectSpec, *, url: str = "") -> str:
    """HTML واحد مستقل. الألوان والخطوط من نفس نظام التصميم (كحلي/أخضر/نبيتي)."""
    from builders import theme_of
    th, L = theme_of(spec), labels(spec.lang)
    rtl = spec.lang == "ar"
    quiz = []
    answers = [q.a for q in res.qa]
    for i, qa in enumerate(res.qa):
        others = [a for j, a in enumerate(answers) if j != i]
        picks = [others[(i + k) % len(others)] for k in range(min(2, len(others)))] if others else []
        opts = [qa.a] + picks
        shift = i % len(opts)
        opts = opts[shift:] + opts[:shift]  # ترتيب ثابت لكل سؤال، مش عشوائي في كل فتح
        quiz.append({"q": qa.q, "o": opts, "a": qa.a})
    cards = "".join(
        f'<article class="card"><div class="no">{i:02d}</div><h3>{_esc(s.title)}</h3>'
        f'<p>{_esc(s.body.splitlines()[0][:400])}</p></article>' for i, s in enumerate(res.sections, 1))
    srcs = "".join(f'<li><span class="n">{i}</span><div><b>{_esc(s.title)}</b>'
                   f'<a href="{_esc(s.url)}" dir="ltr">{_esc(s.url)}</a></div></li>'
                   for i, s in enumerate(res.sources, 1))
    data = __import__("json").dumps(quiz, ensure_ascii=False).replace("</", "<\\/")
    names = f'<div class="by">{_esc(L["by"].format(spec.names))}</div>' if spec.names else ""
    qr_note = ""
    return f"""<!doctype html><html lang="{spec.lang}" dir="{'rtl' if rtl else 'ltr'}"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(res.title)}</title><style>
:root{{--p:#{th.primary};--a:#{th.accent};--l:#{th.light};--t1:#{th.tint1};--ink:#{th.ink};--mut:#{th.muted};--rule:#{th.rule}}}
*{{box-sizing:border-box;-webkit-tap-highlight-color:transparent}}
body{{margin:0;background:#f4f6f8;color:var(--ink);font-family:'Noto Naskh Arabic','Noto Sans Arabic',system-ui,sans-serif;
  line-height:1.75;font-size:17px}}
.wrap{{max-width:760px;margin:0 auto;background:#fff;min-height:100vh;box-shadow:0 0 40px rgba(0,0,0,.06)}}
header{{background:var(--p);color:#fff;padding:26px 20px 22px;position:relative;overflow:hidden}}
header:after{{content:"";position:absolute;inset-inline-start:0;top:0;bottom:0;width:7px;background:var(--a)}}
header .grade{{font-size:12px;color:var(--l);letter-spacing:.4px}}
header .subj{{font-size:14px;color:var(--l);margin:6px 0 14px}}
header h1{{font-family:'Noto Kufi Arabic',system-ui,sans-serif;font-size:26px;line-height:1.35;margin:0}}
header .by{{margin-top:12px;font-size:13px;color:var(--l)}}
.strip{{display:flex;height:6px}} .strip i{{flex:1;background:var(--a)}} .strip i:nth-child(2n){{background:var(--l)}}
main{{padding:22px 20px 40px}}
h2{{font-family:'Noto Kufi Arabic',system-ui,sans-serif;font-size:19px;color:var(--p);margin:30px 0 14px;
  padding:8px 12px;background:var(--t1);border-inline-start:4px solid var(--a)}}
.card{{background:#fff;border:1px solid var(--rule);border-radius:14px;padding:16px 16px 10px;margin:0 0 14px;position:relative}}
.card .no{{position:absolute;inset-inline-start:-1px;top:-1px;background:var(--a);color:#fff;font-weight:700;font-size:13px;
  padding:4px 10px;border-radius:12px 0 12px 0}}
.card h3{{margin:10px 0 6px;font-size:16px;color:var(--p);font-family:'Noto Kufi Arabic',system-ui,sans-serif}}
.card p{{margin:0 0 8px;font-size:14.5px;color:#37424d}}
ol.src{{list-style:none;margin:0;padding:0}}
ol.src li{{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px dashed var(--rule);font-size:13.5px}}
ol.src .n{{background:var(--p);color:#fff;border-radius:8px;min-width:26px;text-align:center;font-weight:700;font-size:12px;padding:2px 0}}
ol.src a{{display:block;color:var(--mut);font-size:11.5px;word-break:break-all;text-decoration:none}}
#quiz{{margin-top:8px}}
.qbox{{border:1px solid var(--rule);border-radius:16px;padding:16px;margin-bottom:14px}}
.qhead{{display:flex;justify-content:space-between;align-items:center;font-size:12.5px;color:var(--mut);margin-bottom:8px}}
.bar{{height:7px;background:var(--t1);border-radius:99px;overflow:hidden;margin-bottom:14px}}
.bar i{{display:block;height:100%;background:var(--a);width:0;transition:width .3s}}
.qtext{{font-family:'Noto Kufi Arabic',system-ui,sans-serif;font-size:16.5px;color:var(--p);margin:0 0 12px}}
.opt{{display:block;width:100%;text-align:start;background:#fff;border:1.5px solid var(--rule);border-radius:12px;
  padding:12px 14px;margin-bottom:9px;font:inherit;font-size:15px;color:var(--ink);cursor:pointer}}
.opt:active{{transform:scale(.99)}}
.opt.ok{{border-color:#1a9c6b;background:#e9f8f1}}
.opt.no{{border-color:#c0392b;background:#fdecea}}
.opt[disabled]{{opacity:.85}}
.fb{{font-size:14px;margin-top:6px;min-height:22px}}
.fb.ok{{color:#1a7f57}} .fb.no{{color:#a93226}}
#score{{display:none;background:var(--p);color:#fff;border-radius:18px;padding:26px 20px;text-align:center;margin-top:8px}}
#score .big{{font-family:'Noto Kufi Arabic',system-ui,sans-serif;font-size:46px;line-height:1;color:var(--a)}}
#score p{{color:var(--l);margin:8px 0 16px}}
#score button{{background:var(--a);color:#fff;border:0;border-radius:12px;padding:12px 22px;font:inherit;font-weight:700}}
footer{{padding:18px 20px;color:var(--mut);font-size:12px;text-align:center;border-top:1px solid var(--rule)}}
@media print{{body{{background:#fff}} .wrap{{box-shadow:none}} #quiz{{display:none}}}}
</style></head><body><div class="wrap">
<header><div class="grade">{_esc(L["grade"])}</div>
<div class="subj">{_esc(L["subject"].format(subject_name(spec.subject, spec.lang)))}</div>
<h1>{_esc(res.title)}</h1>{names}</header>
<div class="strip"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
<main>
<h2>{_esc(L["toc"] if rtl else "Contents")}</h2>{cards}
<h2>{_esc(L["refs"])}</h2><ol class="src">{srcs}</ol>
<h2>{_esc("اختبر نفسك" if rtl else "Test yourself")}</h2>
<div class="qbox" id="quiz"><div class="qhead"><span id="qn"></span><span id="qs"></span></div>
<div class="bar"><i id="qbar"></i></div><p class="qtext" id="qq"></p><div id="qopts"></div><div class="fb" id="qfb"></div></div>
<div id="score"><div class="big" id="scbig"></div><p id="sctext"></p><button onclick="restart()">{_esc("جرّب تاني" if rtl else "Try again")}</button></div>
</main>
<footer>{_esc(subject_name(spec.subject, spec.lang))} · {_esc(config.ACADEMIC_YEAR)}</footer></div>
<script>
const Q={data},T={{"i":0,"s":0,"locked":false,"order":[]}};
const el=id=>document.getElementById(id);
function start(){{T.order=Q.map((_,i)=>i);T.i=0;T.s=0;el('score').style.display='none';el('quiz').style.display='block';draw();}}
function draw(){{const q=Q[T.order[T.i]];T.locked=false;
 el('qn').textContent='{(("سؤال" if rtl else "Question"))} '+(T.i+1)+' / '+Q.length;
 el('qs').textContent='{("النقاط" if rtl else "Score")}: '+T.s;
 el('qbar').style.width=(100*T.i/Q.length)+'%';
 el('qq').textContent=q.q;el('qfb').textContent='';el('qfb').className='fb';
 const box=el('qopts');box.innerHTML='';
 q.o.forEach((o,k)=>{{const b=document.createElement('button');b.className='opt';b.textContent=o;
  b.onclick=()=>pick(b,o,q);box.appendChild(b);}});}}
function pick(btn,o,q){{if(T.locked)return;T.locked=true;
 const ok=o===q.a;btn.classList.add(ok?'ok':'no');
 [...document.querySelectorAll('.opt')].forEach(b=>{{b.disabled=true;if(b.textContent===q.a)b.classList.add('ok');}});
 const fb=el('qfb');fb.className='fb '+(ok?'ok':'no');
 fb.textContent=ok?'{("إجابة صح 👏" if rtl else "Correct")}':'{("مش دقيقة — الإجابة الصح متلوّنة." if rtl else "Not quite — the correct answer is highlighted.")}';
 if(ok)T.s++;el('qs').textContent='{("النقاط" if rtl else "Score")}: '+T.s;
 setTimeout(()=>{{T.i++;if(T.i<Q.length)draw();else finish();}},ok?650:1400);}}
function finish(){{el('quiz').style.display='none';el('score').style.display='block';
 el('scbig').textContent=T.s+' / '+Q.length;
 const pct=Math.round(100*T.s/Q.length);
 el('sctext').textContent=pct>=80?'{("ممتاز، انت جاهز للمناقشة 🎉" if rtl else "Great — you are ready")}':pct>=50?'{("كويس، راجع الأسئلة اللي غلطت فيها." if rtl else "Good — review the ones you missed.")}':'{("راجع كبسولة المناقشة وجرّب تاني." if rtl else "Review the capsule and try again.")}';}}
function restart(){{start();}}
if(Q.length)start();else{{el('quiz').style.display='none';}}
</script></body></html>"""
