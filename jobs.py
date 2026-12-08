"""تنفيذ المشاريع: الطابور، التوليد، التسليم، وتنظيف الملفات القديمة."""
import asyncio
import json
import logging
import shutil
import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, replace
from pathlib import Path

from telegram.error import Forbidden, TelegramError

import builders
import config
import htmldoc
import obs
import research
import retry
import study
import webpage
import texts as T
from models import ProjectSpec, result_from_json, result_to_json
from packages import PACKAGES
from ui import ikb, prices_kb, redact, safe_name, split_text

log = logging.getLogger("bot")

# نوع الملف → (اسمه على القرص، الاسم اللي بيظهر للطالب) — الترتيب هو ترتيب الإرسال
FILES = {
    "docx": ("research.docx", "البحث"),
    "pdf": ("research.pdf", "البحث (PDF)"),
    "capsule": ("discussion_capsule.docx", "كبسولة المناقشة"),
    "pptx": ("presentation.pptx", "العرض التقديمي"),
    "script": ("presentation_script.docx", "سكريبت العرض"),
    "poster": ("poster.docx", "البوستر"),
    "poster_pdf": ("poster.pdf", "البوستر (PDF)"),
    "capsule_pdf": ("discussion_capsule.pdf", "كبسولة المناقشة (PDF)"),
    "script_pdf": ("presentation_script.pdf", "سكريبت العرض (PDF)"),
    "study": ("study_sessions.zip", "ملف المذاكرة (6 جلسات)"),
    "cover_print": ("cover_print.pdf", "الغلاف (نسخة جاهزة للطباعة)"),
    "poster_print": ("poster_print.pdf", "البوستر (نسخة جاهزة للطباعة)"),
}


@dataclass
class Job:
    pid: int
    chat_id: int
    uid: int
    spec: ProjectSpec
    trial: bool


def job_from_row(r) -> Job:
    spec = ProjectSpec(r["subject"], r["topic"], r["package"], r["names"] or "", r["lang"], r["theme"])
    return Job(r["id"], r["chat_id"] or r["tg_id"], r["tg_id"], spec, bool(r["is_trial"]))


def project_dir(pid: int) -> Path:
    return Path(config.OUTPUT_DIR) / str(pid)


def saved_files(pid: int) -> dict[str, Path]:
    folder = project_dir(pid)
    return {kind: folder / disk for kind, (disk, _) in FILES.items() if (folder / disk).exists()}


async def _send_file(bot, chat_id: int, path: Path, filename: str) -> None:
    async def once():
        with open(path, "rb") as f:  # بنفتح الملف من الأول في كل محاولة
            await bot.send_document(chat_id, f, filename=filename)

    # مؤقت (شبكة/429/5xx) بيتعاد بانتظار متزايد؛ دائم (متحظر، ملف كبير، طلب غلط) بيطلع فوراً
    await retry.call_with_retry(once, attempts=4, base=1.0, cap=20.0, what=f"send {filename}")


RESEND_LABEL = "📥 ابعت الملفات تاني"
REPDF_LABEL = "🔄 حوّلها PDF تاني"


def expected_kinds(package: str) -> list[str]:
    """الملفات اللي الباقة وعدت بيها (بترتيب الإرسال). الـ PDF منها."""
    return [k for k in FILES if k in PACKAGES[package].files]


async def send_project_files(bot, chat_id: int, pid: int, topic: str,
                             package: str | None = None, progress=None) -> dict[str, str]:
    """بيبعت الملفات المحفوظة واحد واحد، وبيرجع حالة كل ملف: sent / failed / missing.

    مابنوقفش عند أول ملف بيفشل: الطالب بياخد اللي قدرنا عليه، وبنقولّه الناقص وزرار يعيد بيه.
    missing = الملف ماتعملش أصلاً (غالباً تحويل PDF فشل)، وده غير failed (اتعمل بس الإرسال فشل).
    """
    status: dict[str, str] = {}
    blocked = False
    files = saved_files(pid)
    total = max(len(expected_kinds(package)) if package in PACKAGES else len(files), 1)
    sent_count = 0
    for kind, path in files.items():
        if blocked:  # الطالب حاظر البوت: باقي الملفات مش هتوصل برضه
            status[kind] = "failed"
            continue
        try:
            await _send_file(bot, chat_id, path, f"{FILES[kind][1]} - {safe_name(topic)}{path.suffix}")
            status[kind] = "sent"
        except (TelegramError, OSError) as e:
            blocked = isinstance(e, Forbidden)
            log.warning("could not send %s of project %s (%s): %s", kind, pid,
                        retry.classify_telegram(e), redact(str(e)))
            status[kind] = "failed"
        sent_count += 1
        if progress:
            await progress(97 + int(3 * sent_count / total), f"ببعت الملف {sent_count} من {total}")
    if package in PACKAGES:
        for kind in expected_kinds(package):
            if kind not in status:
                status[kind] = "missing"
    return status


def missing_files(status: dict[str, str]) -> list[str]:
    return [k for k, v in status.items() if v == "missing"]


def done_buttons(pid: int, package: str):
    pkg = PACKAGES[package]
    rows = []
    if pkg.practice:
        rows.append([("🎤 تدريب على المناقشة", f"practice:{pid}")])
    if pkg.review:
        rows.append([("📝 مراجعة مسودتي", f"review:{pid}")])
    return rows


def rating_kb(pid: int):
    # 🔴 1-2 · 🔵 3 · 🟢 4-5
    style = lambda n: "danger" if n <= 2 else "primary" if n == 3 else "success"  # noqa: E731
    return ikb([(f"{n}⭐", f"rate:{pid}:{n}", style(n)) for n in range(1, 6)])


async def _delete_quiet(msg) -> None:
    if msg is None:
        return
    try:
        await msg.delete()
    except TelegramError:
        pass


async def _pdf(maker, path: Path) -> bool:
    """HTML → PDF في thread. أي فشل (WeasyPrint مش متسطّب، خط ناقص، استثناء) = False مش انهيار."""
    try:
        await asyncio.to_thread(htmldoc.render_pdf, maker(), path)
        return True
    except htmldoc.RendererUnavailable as e:
        log.warning("PDF renderer unavailable: %s", e)
    except Exception:  # noqa: BLE001
        log.exception("could not render %s", path.name)
    return False


async def _build_outputs(result, spec, pkg, outdir: Path, progress=None) -> dict[str, Path]:
    """كل ملفات المشروع من نتيجة البحث: Word + PDF مصمّم من HTML + الجلسات + الموقع.

    بتستخدم كمان في تعديل الغلاف: نفس النتيجة، أسماء جديدة، من غير إعادة توليد.
    """
    if progress:
        await progress(97, "بجهّز ملفات Word والعرض")
    files = await asyncio.to_thread(builders.build_all, result, spec, outdir, pkg.files)
    # الـ PDF هو النسخة المصمّمة (HTML → WeasyPrint). لو المولّد مش موجود، الـ Word لسه بيتبعت
    makers = [
        ("pdf", lambda: htmldoc.research_html(result, spec, full_sources=pkg.sources_page)),
        ("capsule_pdf", lambda: htmldoc.capsule_html(result, spec)),
        ("script_pdf", lambda: htmldoc.script_html(result, spec)),
        ("poster_pdf", lambda: htmldoc.poster_html(result, spec)),
        ("cover_print", lambda: htmldoc.cover_html(result, spec, print_mode=True)),
        ("poster_print", lambda: htmldoc.poster_html(result, spec, print_mode=True)),
    ]
    for kind, maker in makers:
        if kind not in pkg.files:
            continue
        if kind.startswith("poster") and not result.poster:
            continue
        path = outdir / FILES[kind][0]
        if not await _pdf(maker, path):
            log.warning("%s was not produced (PDF renderer)", kind)
        else:
            files[kind] = path
        if progress:
            await progress(98, "بجهّز نسخ PDF المصمّمة")
    if pkg.site:  # الموقع الأول عشان يتحط جوّه ملف الجلسات
        if progress:
            await progress(99, "بجهّز الموقع وملف المذاكرة")
        await _build_site(result, spec, outdir)
    if "study" in pkg.files:
        await _build_study(result, spec, outdir)
        files["study"] = outdir / "study_sessions.zip"
    if progress:
        await progress(99, "خلصت تجهيز كل الملفات")
    return files


async def _generate(ai, job: Job, progress) -> None:
    """بيولّد البحث نفسه، وبعدين كل الملفات."""
    pkg = PACKAGES[job.spec.package]
    result = await research.run_pipeline(ai, job.spec, progress)
    outdir = project_dir(job.pid)
    await _build_outputs(result, job.spec, pkg, outdir, progress)
    (outdir / "qa.json").write_text(
        json.dumps([{"q": x.q, "a": x.a} for x in result.qa], ensure_ascii=False), encoding="utf-8"
    )
    (outdir / "result.json").write_text(result_to_json(result), encoding="utf-8")  # لتعديل الغلاف بدون إعادة توليد


async def rebuild_with_names(pid: int, spec: ProjectSpec, names: str) -> bool:
    """تعديل الغلاف: بيعيد بناء كل الملفات من result.json المحفوظ بأسماء جديدة (من غير توليد جديد)."""
    outdir = project_dir(pid)
    try:
        result = result_from_json((outdir / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        log.warning("cover edit: result.json is missing or broken")
        return False
    new_spec = replace(spec, names=names)
    await _build_outputs(result, new_spec, PACKAGES[spec.package], outdir)
    return True


async def _build_study(result, spec, outdir: Path) -> None:
    """6 جلسات: Word + PDF لكل جلسة، جوّه study_sessions.zip."""

    def pdf_session(session, path):
        try:
            htmldoc.render_pdf(htmldoc.session_html(result, spec, session), path)
            return path
        except Exception:  # noqa: BLE001 — PDF الجلسة إضافي
            log.warning("session %s PDF failed", session.n)
            return None

    extras = {}
    site = outdir / "site.html"
    if site.exists():
        extras["site/site.html"] = site
    qr = outdir / "qr.png"
    if qr.exists():
        extras["site/qr.png"] = qr
    await asyncio.to_thread(study.build_study_zip, result, spec, outdir, extras=extras, pdf=pdf_session)


async def _build_site(result, spec, outdir: Path) -> None:
    url = webpage.site_url(config.SITE_BASE_URL, outdir.name)
    (outdir / "site.html").write_text(webpage.build_site(result, spec, url=url), encoding="utf-8")
    qr = outdir / "qr.png"
    if not url:
        qr.unlink(missing_ok=True)  # من غير لينك مفيش QR (مش هنبعت كود بايظ)
        return
    try:
        await asyncio.to_thread(webpage.qr_png, url, qr)
    except Exception:  # noqa: BLE001 — الـ QR إضافي
        log.warning("could not build the QR", exc_info=True)


async def _report_failure(app, job: Job, error: Exception, status_msg) -> None:
    err = redact(f"{type(error).__name__}: {error}")[:300]
    log.error("job %s failed: %s", job.pid, err, exc_info=error)
    app.bot_data["db"].fail_and_refund(job.pid, err)
    await _delete_quiet(status_msg)
    for chat, text in [(job.chat_id, T.FAILED)] + [(a, f"❌ مشروع #{job.pid} فشل\n{err}") for a in config.ADMIN_IDS]:
        try:
            await app.bot.send_message(chat, text)
        except TelegramError:
            pass


def stopping(app) -> bool:
    ev = app.bot_data.get("stopping")
    return bool(ev and ev.is_set())


async def process_job(app, job: Job) -> None:
    db, ai, bot = app.bot_data["db"], app.bot_data["ai"], app.bot
    if stopping(app):
        return  # بنقفل: المشروع يفضل queued في القاعدة ويكمل بعد التشغيل
    if not db.claim(job.pid):
        return  # الطالب لغاه وهو في الطابور
    status_msg = None
    last = {"t": 0.0, "txt": ""}

    async def progress(pct: int, label: str) -> None:
        now = time.monotonic()
        txt = T.progress(label, pct)
        if status_msg is None or txt == last["txt"] or (now - last["t"] < 1.2 and pct < 100):
            return
        last.update(t=now, txt=txt)
        try:
            await status_msg.edit_text(txt)
        except TelegramError:
            pass

    # 1) التوليد — أي فشل هنا يرجّع الرصيد
    try:
        status_msg = await bot.send_message(job.chat_id, T.progress("بدأت الشغل", 0))
        if job.trial:
            text = await research.run_trial(ai, job.spec)
            await _delete_quiet(status_msg)
            for part in split_text(text):
                await bot.send_message(job.chat_id, part)
            await bot.send_message(job.chat_id, T.TRIAL_DONE, reply_markup=prices_kb())
            db.set_status(job.pid, "done")
            return
        await _generate(ai, job, progress)
    except Exception as e:  # noqa: BLE001
        await _report_failure(app, job, e, status_msg)
        return

    # التذكير الشهري: بيتسجّل قبل التسليم عشان يفضل شغال لو الإرسال اتقطع
    if PACKAGES[job.spec.package].reminder:
        due = (datetime.now(timezone.utc) + timedelta(days=config.REMINDER_DAYS)).isoformat(timespec="seconds")
        qa = (project_dir(job.pid) / "qa.json").read_text(encoding="utf-8") if (project_dir(job.pid) / "qa.json").exists() else "[]"
        db.schedule_reminder(job.pid, job.uid, job.chat_id, due, qa)

    # 2) التسليم — الملفات محفوظة خلاص، فلو الإرسال فشل مفيش استرجاع رصيد: الطالب ينزّلها من «مشاريعي»
    db.set_status(job.pid, "done")
    try:
        status = await send_project_files(bot, job.chat_id, job.pid, job.spec.topic, job.spec.package, progress)
        if status:
            db.set_delivery(job.pid, status)  # بنسجّل مين اتسلم ومين لأ (وmissing لو PDF ماتعملش)
        if not status or "failed" in status.values():
            # الباكدج مش كامل: رسالة واضحة + زرار إعادة إرسال بدل ما الطالب يستنتج بنفسه
            await bot.send_message(job.chat_id, T.SEND_FAILED,
                                   reply_markup=ikb([(RESEND_LABEL, f"resend:{job.pid}")]))
            return
        buttons = done_buttons(job.pid, job.spec.package)
        await bot.send_message(job.chat_id, T.DONE, reply_markup=ikb(*buttons) if buttons else None)
        if missing_files(status):
            # مش هنسيب الطالب يفتكر إن الباكدج كامل: نقوله إيه الناقص وإزاي ياخده
            await bot.send_message(job.chat_id, T.PDF_MISSING, reply_markup=ikb([(REPDF_LABEL, f"repdf:{job.pid}")]))
        await progress(100, "اكتمل المشروع وتسليم الملفات")
        await bot.send_message(job.chat_id, T.RATE_ASK, reply_markup=rating_kb(job.pid))
    except Exception as e:  # noqa: BLE001
        log.warning("delivery of job %s failed: %s", job.pid, redact(str(e)))
        try:
            await bot.send_message(job.chat_id, T.SEND_FAILED)
        except TelegramError:
            pass


async def worker(app, n: int) -> None:
    queue: asyncio.Queue = app.bot_data["queue"]
    busy: set = app.bot_data.setdefault("busy", set())
    while True:
        job: Job = await queue.get()
        token = obs.current_job.set(job.pid)  # كل لوج جوه الشغل ياخد رقم المشروع
        busy.add(job.pid)
        try:
            await process_job(app, job)
        except asyncio.CancelledError:
            # الإيقاف قطع الشغل بعد مهلة الانتظار: نرجّعه للطابور والرصيد زي ما هو
            if app.bot_data["db"].requeue(job.pid):
                log.warning("job interrupted by shutdown, returned to the queue (credit intact)")
            raise
        except Exception:  # noqa: BLE001
            log.exception("worker %s crashed", n)
            app.bot_data["db"].fail_and_refund(job.pid, "worker crash")
        finally:
            busy.discard(job.pid)
            obs.current_job.reset(token)
            queue.task_done()


async def drain(app, grace: float | None = None, poll: float = 0.5) -> None:
    """إيقاف آمن: مفيش شغل جديد، المشاريع الشغالة تخلّص (لحد مهلة)، وبعدها نقفل العمال.

    اللي ما خلّصش في المهلة بيتلغي والعامل بيرجّعه للطابور (CancelledError)،
    واللي لسه ما بدأش أصلاً فاضل queued في القاعدة. فمفيش مشروع بيضيع ولا رصيد بيتخصم تاني.
    """
    grace = config.SHUTDOWN_GRACE if grace is None else grace
    ev = app.bot_data.get("stopping")
    if ev is not None:
        ev.set()
    busy = app.bot_data.get("busy", set())
    deadline = time.monotonic() + grace
    if busy:
        log.info("shutdown: waiting up to %ds for %d running job(s): %s", grace, len(busy), sorted(busy))
    while busy and time.monotonic() < deadline:
        await asyncio.sleep(poll)
    tasks = app.bot_data.get("workers", [])
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)  # نستنى الإلغاء يخلص (وفيه الإرجاع للطابور)
    log.info("shutdown: workers stopped")


def cleanup_old() -> None:
    root = Path(config.OUTPUT_DIR)
    if not root.exists():
        return
    cutoff = time.time() - config.KEEP_DAYS * 86400
    for d in root.iterdir():
        if d.is_dir() and d.name != "_tmp" and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


async def cleanup_loop(every: float = 6 * 3600) -> None:
    while True:
        try:
            await asyncio.to_thread(cleanup_old)
        except Exception:  # noqa: BLE001
            log.exception("cleanup failed")
        await asyncio.sleep(every)
