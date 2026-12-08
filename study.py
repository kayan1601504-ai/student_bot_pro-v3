"""ملف المذاكرة: 6 جلسات مولّدة من محتوى المشروع نفسه (من غير نداء للموديل)، كل جلسة DOCX وPDF.

الجلسة: هدف، اللي هتذاكره، نقاط أساسية، أسئلة اختبر بيها نفسك، وخطة قصيرة.
"""
import re
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from models import ProjectSpec, ResearchResult

SESSIONS = 6
LABELS_AR = dict(session="الجلسة", goal="هدف الجلسة", study="اللي هتذاكره", points="نقاط أساسية",
                 test="اختبر نفسك", plan="خطة قصيرة", folder="جلسات المذاكرة")
PLAN = [
    "10 دقايق: اقرا الأجزاء اللي فوق من غير ما تكتب",
    "15 دقيقة: لخّص كل نقطة بجملة من عندك",
    "10 دقايق: جاوب أسئلة «اختبر نفسك» من غير ما تبص",
    "5 دقايق: راجع اللي غلطت فيه واكتبه في ورقة",
]
SELF_Q = "اشرح بكلماتك: {}"
GOAL = "في آخر الجلسة تقدر تشرح: {}"


@dataclass
class Session:
    n: int
    title: str
    goal: str
    topics: list[str]
    points: list[str]
    questions: list[str]
    plan: list[str] = field(default_factory=lambda: list(PLAN))


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.؟!?])\s+", text) if 25 <= len(s.strip()) <= 220]


def make_sessions(res: ResearchResult, n: int = SESSIONS) -> list[Session]:
    # كل فقرة وحدة، بتفضل تابعة لقسمها، وبنقسمها على n جلسات متتالية
    units: list[tuple[str, str]] = []
    for sec in res.sections:
        for para in (p.strip() for p in re.split(r"\n+", sec.body) if p.strip()):
            units.append((sec.title, para))
    if not units:
        units = [(s.title, s.title) for s in res.sections] or [(res.title, res.title)]
    size = max(1, -(-len(units) // n))  # تقسيم بالسقف
    chunks = [units[i * size:(i + 1) * size] for i in range(n)]
    chunks = [c for c in chunks if c]
    while len(chunks) < n:  # فقرات قليلة: كرّر آخر جزء بدل ما نطلع جلسة فاضية
        chunks.append(chunks[-1])
    out: list[Session] = []
    for i, chunk in enumerate(chunks[:n]):
        topics = list(dict.fromkeys(t for t, _ in chunk))
        points: list[str] = []
        for _, para in chunk:
            sents = _sentences(para)
            if sents:
                points.append(sents[0])
        points = list(dict.fromkeys(points))[:5] or [chunk[0][1][:200]]
        qs = [f"{qa.q}" for qa in res.qa[i::n][:2]]
        qs.append(SELF_Q.format(topics[0]))
        out.append(Session(i + 1, topics[0], GOAL.format("، ".join(topics[:3])), topics, points, qs))
    return out


def build_session_docx(res: ResearchResult, spec: ProjectSpec, session: Session, path: Path) -> Path:
    """نفس الهوية بتاعة البحث (ماستهيد ملوّن + عناوين على شريط) بس أخف وأقصر."""
    import builders as B
    spec = replace(spec, lang="ar")  # عناوين الجلسات بالعربي، حتى لو البحث بلغة تانية
    th, rtl = B.theme_of(spec), True
    display, body = B.fonts_for("ar")
    doc = B._new_doc(spec, kind=f"{LABELS_AR['session']} {session.n}")
    B._masthead(doc, spec, f"{LABELS_AR['session']} {session.n} / {SESSIONS}", session.title,
                chip=res.title[:80])
    blocks = [(LABELS_AR["goal"], [session.goal]), (LABELS_AR["study"], session.topics),
              (LABELS_AR["points"], session.points), (LABELS_AR["test"], session.questions),
              (LABELS_AR["plan"], session.plan)]
    wash = B._mix(th.accent, "FFFFFF", 0.82)
    for head, items in blocks:
        h = B._p(doc, head, size=B.SCALE.h2, bold=True, color=th.primary, font=display, rtl=rtl, before=10, after=6,
                 keep=True)
        B._par_shade(h, wash)
        B._par_borders(h, right=(th.accent, 36, 8))
        for item in items:
            par = B._p(doc, "", indent=0.7, first=-0.7, after=3, line=1.5, rtl=rtl)
            B._run(par, "◆  ", 9, True, th.accent, B.FONT_UI, rtl=rtl)
            B._run(par, item, B.SCALE.body, False, th.ink, body, rtl=rtl)
    return B._save(doc, spec, path)


def build_study_zip(res: ResearchResult, spec: ProjectSpec, outdir: Path, *, extras: dict[str, Path] | None = None,
                    pdf=None) -> Path:
    """study_sessions.zip: docx/ (6 ملفات) + pdf/ (6 ملفات لو pdf دالة تحوّل session → ملف) + extras (مثلاً الموقع).

    pdf: دالة (session, path) → Path|None. لو فشلت الجلسة بتتخطى من غير ما تكسر الـ zip.
    """
    outdir.mkdir(parents=True, exist_ok=True)
    work = outdir / "_study"
    work.mkdir(exist_ok=True)
    sessions = make_sessions(res)
    zpath = outdir / "study_sessions.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for s in sessions:
            d = build_session_docx(res, spec, s, work / f"session-{s.n}.docx")
            zf.write(d, f"docx/session-{s.n}.docx")
            if pdf:
                try:
                    made = pdf(s, work / f"session-{s.n}.pdf")
                except Exception:  # noqa: BLE001 — PDF الجلسة إضافي، الـ DOCX موجود
                    made = None
                if made:
                    zf.write(made, f"pdf/session-{s.n}.pdf")
        for arc, p in (extras or {}).items():
            if p and Path(p).exists():
                zf.write(p, arc)
    for f in work.iterdir():
        f.unlink(missing_ok=True)
    work.rmdir()
    return zpath
