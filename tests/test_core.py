"""اختبارات بتشتغل أوفلاين: من غير تيليجرام ولا Gemini حقيقيين.
التشغيل:  python -m unittest discover -s tests -v   (من فولدر المشروع)
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

TMP = tempfile.mkdtemp(prefix="botTest_")


def _doc_text(doc) -> str:
    """كل نص المستند: الفقرات + الجداول (حتى المتداخلة) + الهيدر والفوتر."""
    parts = []

    def walk(container):
        parts.extend(p.text for p in container.paragraphs)
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    walk(cell)

    walk(doc)
    for sec in doc.sections:
        walk(sec.header)
        walk(sec.footer)
    return "\n".join(parts)
os.environ.update(DB_PATH=":memory:", OUTPUT_DIR=TMP, ADMIN_IDS="1", WORKERS="1", SECTION_CONCURRENCY="2")
# LibreOffice في بيئة الاختبار (لو متاح)
_wrapper = "/mnt/skills/public/docx/scripts/office/soffice.py"
os.environ["SOFFICE_CMD"] = f"python3 {_wrapper}" if os.path.exists(_wrapper) else "soffice"


# ---------------------------------------------------------------- ستابات تيليجرام
def _install_telegram_stubs() -> None:
    class _Obj:
        def __init__(self, *a, **k):
            self.args, self.kwargs = a, k

    tg = types.ModuleType("telegram")
    tg.Update = type("Update", (), {"ALL_TYPES": None})
    tg.InlineKeyboardButton = _Obj
    tg.KeyboardButton = _Obj
    tg.InlineKeyboardMarkup = _Obj
    tg.ReplyKeyboardMarkup = _Obj
    tg.BotCommand = _Obj
    const = types.ModuleType("telegram.constants")
    const.ChatAction = types.SimpleNamespace(TYPING="typing")
    const.ParseMode = types.SimpleNamespace(HTML="HTML")
    err = types.ModuleType("telegram.error")
    err.TelegramError = type("TelegramError", (Exception,), {})
    # نفس شجرة الأخطاء في المكتبة الحقيقية (BadRequest فرع من NetworkError)
    err.NetworkError = type("NetworkError", (err.TelegramError,), {})
    err.TimedOut = type("TimedOut", (err.NetworkError,), {})
    err.BadRequest = type("BadRequest", (err.NetworkError,), {})
    err.Forbidden = type("Forbidden", (err.TelegramError,), {})
    err.InvalidToken = type("InvalidToken", (err.TelegramError,), {})
    err.ChatMigrated = type("ChatMigrated", (err.TelegramError,), {})

    class _RetryAfter(err.TelegramError):
        def __init__(self, retry_after):
            super().__init__(f"Flood control exceeded. Retry in {retry_after} seconds")
            self.retry_after = retry_after

    err.RetryAfter = _RetryAfter
    ext = types.ModuleType("telegram.ext")
    ext.Application = ext.CallbackQueryHandler = ext.CommandHandler = ext.MessageHandler = _Obj
    ext.PersistenceInput = ext.PicklePersistence = _Obj
    ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
    ext.filters = types.SimpleNamespace()
    sys.modules.update({"telegram": tg, "telegram.constants": const, "telegram.error": err, "telegram.ext": ext})


_install_telegram_stubs()

import ai as ai_mod  # noqa: E402
import builders  # noqa: E402
import bot  # noqa: E402
import research  # noqa: E402
from db import Database  # noqa: E402
from keypool import KeyPool  # noqa: E402
from models import ProjectSpec  # noqa: E402
from sample_data import sample_result  # noqa: E402


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ---------------------------------------------------------------- مفاتيح
class KeyPoolTests(unittest.TestCase):
    def test_round_robin_and_cooldown(self):
        t = [0.0]
        pool = KeyPool(["k1", "k2", "k2", "k3"], base_cooldown=10, clock=lambda: t[0])
        self.assertEqual(len(pool), 3)  # التكرار اتشال
        self.assertEqual([pool.acquire()[1] for _ in range(4)], ["k1", "k2", "k3", "k1"])
        pool.report_rate_limited(1)  # k2 في راحة 10 ثواني
        self.assertEqual({pool.acquire()[1] for _ in range(4)}, {"k1", "k3"})
        t[0] = 11
        self.assertIn("k2", [pool.acquire()[1] for _ in range(3)])

    def test_all_cooling_and_escalation(self):
        t = [0.0]
        pool = KeyPool(["a"], base_cooldown=10, max_cooldown=25, clock=lambda: t[0])
        pool.report_rate_limited(0)
        self.assertIsNone(pool.acquire())
        self.assertEqual(pool.next_available_in(), 10)
        t[0] = 10
        pool.report_rate_limited(0)  # التانية: 20
        self.assertEqual(pool.next_available_in(), 20)
        t[0] = 30
        pool.report_rate_limited(0)  # التالتة: 40 لكن السقف 25
        self.assertEqual(pool.next_available_in(), 25)

    def test_bad_key_disabled(self):
        pool = KeyPool(["a", "b"])
        pool.report_bad_key(0)
        self.assertEqual([pool.acquire()[1] for _ in range(3)], ["b", "b", "b"])
        pool.report_bad_key(1)
        self.assertIsNone(pool.next_available_in())


class ErrorClassTests(unittest.TestCase):
    def test_classify(self):
        E = lambda msg, code=None: type("E", (Exception,), {"code": code})(msg)  # noqa: E731
        self.assertEqual(ai_mod.classify_error(E("RESOURCE_EXHAUSTED quota", 429)), "rate")
        self.assertEqual(ai_mod.classify_error(E("API key not valid. Please pass a valid API key.", 400)), "auth")
        self.assertEqual(ai_mod.classify_error(E("The model is overloaded", 503)), "transient")
        self.assertEqual(ai_mod.classify_error(E("bad request schema", 400)), "fatal")

    def test_retry_after(self):
        self.assertEqual(ai_mod.parse_retry_after(Exception("... 'retryDelay': '33s'")), 34.0)
        self.assertEqual(ai_mod.parse_retry_after(Exception("Please retry in 12.5s.")), 13.5)
        self.assertEqual(ai_mod.parse_retry_after(Exception("exceeded GenerateRequestsPerDayPerProject")), 3600.0)
        self.assertIsNone(ai_mod.parse_retry_after(Exception("boom")))


class GeminiClientTests(unittest.TestCase):
    def _client(self, behaviors):
        """behaviors: {key: [نتيجة أو استثناء, ...]}"""
        pool = KeyPool(list(behaviors), base_cooldown=0.01)
        c = ai_mod.GeminiClient(pool, "m", max_wait=5, max_attempts=3)
        calls = []

        async def fake(key, *a, **k):
            calls.append(key)
            r = behaviors[key].pop(0)
            if isinstance(r, Exception):
                raise r
            return ai_mod.GenResult(r)

        c._call = fake
        return c, calls

    def test_rotates_on_429(self):
        rl = type("E", (Exception,), {"code": 429})("RESOURCE_EXHAUSTED")
        c, calls = self._client({"k1": [rl], "k2": ["مرحبا"]})
        res = run(c.generate("x"))
        self.assertEqual(res.text, "مرحبا")
        self.assertEqual(calls, ["k1", "k2"])

    def test_waits_when_all_cooling(self):
        rl = type("E", (Exception,), {"code": 429})("quota")
        c, calls = self._client({"k1": [rl, "ok"]})
        self.assertEqual(run(c.generate("x")).text, "ok")

    def test_bad_key_then_unavailable(self):
        bad = type("E", (Exception,), {"code": 400})("API key not valid")
        c, _ = self._client({"k1": [bad]})
        with self.assertRaises(ai_mod.AIUnavailable):
            run(c.generate("x"))

    def test_fatal_raises_ai_error(self):
        c, _ = self._client({"k1": [ValueError("schema broken")]})
        with self.assertRaises(ai_mod.AIError):
            run(c.generate("x"))

    def test_grounding_429_falls_back_without_search(self):
        """الباقة المجانية بترفض بحث جوجل بـ429: نكمل على نفس المفتاح من غيره بدل ما نعطّله."""
        pool = KeyPool([f"k{i}" for i in range(7)], base_cooldown=0.01)
        c = ai_mod.GeminiClient(pool, "m", max_wait=5)
        seen = []

        async def fake(key, prompt, system, json_mode, grounded, *a):
            seen.append((key, grounded))
            if grounded:
                raise type("E", (Exception,), {"code": 429})("RESOURCE_EXHAUSTED quota")
            return ai_mod.GenResult("نص القسم")

        c._call = fake
        res = run(c.generate("x", grounded=True))
        self.assertEqual(res.text, "نص القسم")
        self.assertFalse(res.grounded)
        self.assertEqual(seen, [("k0", True), ("k0", False)])  # نفس المفتاح، من غير بحث
        self.assertEqual(pool.status()[0]["state"], "ready")   # المفتاح ماتعطّلش
        # الطلب اللي بعده بيتخطى البحث للمفتاح ده من الأول
        run(c.generate("y", grounded=True))
        self.assertEqual(seen[2:], [("k1", True), ("k1", False)])

    def test_grounding_off_never_sends_search(self):
        pool = KeyPool(["k1"], base_cooldown=0.01)
        c = ai_mod.GeminiClient(pool, "m", max_wait=5, grounding="off")
        flags = []

        async def fake(key, prompt, system, json_mode, grounded, *a):
            flags.append(grounded)
            return ai_mod.GenResult("ok")

        c._call = fake
        run(c.generate("x", grounded=True))
        self.assertEqual(flags, [False])

    def test_real_rate_limit_still_cools_key(self):
        """429 على نداء من غير بحث = حد معدل حقيقي: المفتاح بياخد راحة والتدوير بيكمل."""
        rl = type("E", (Exception,), {"code": 429})("quota")
        c, calls = self._client({"k1": [rl], "k2": ["تمام"]})
        self.assertEqual(run(c.generate("x")).text, "تمام")
        self.assertEqual(calls, ["k1", "k2"])

    def test_json_and_grounding_exclusive(self):
        c, _ = self._client({"k1": ["x"]})
        with self.assertRaises(ValueError):
            run(c.generate("x", json_mode=True, grounded=True))


# ---------------------------------------------------------------- قاعدة البيانات
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def test_code_redeem_once(self):
        [code] = self.db.create_codes("plus", 1, qty=2)
        self.assertRegex(code, r"^BK-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(self.db.redeem_code(10, code.lower() + " "), ("plus", 2))
        self.assertIsNone(self.db.redeem_code(11, code))  # مستخدم قبل كده
        self.assertIsNone(self.db.redeem_code(10, "BK-NOPE-NOPE"))
        self.assertEqual(self.db.wallet(10), {"plus": 2})

    def test_credits_and_trial(self):
        self.db.upsert_user(5, "a", "a")
        self.db.add_credit(5, "basic", 1)
        self.assertTrue(self.db.consume_credit(5, "basic"))
        self.assertFalse(self.db.consume_credit(5, "basic"))
        self.assertTrue(self.db.mark_trial_used(5))
        self.assertFalse(self.db.mark_trial_used(5))

    def test_recover_requeues_waiting_and_refunds_running(self):
        self.db.add_credit(7, "pro", 1)
        running = self.db.start_project(7, 7, "pro", "s", "t", "", False)
        self.assertTrue(self.db.claim(running))
        waiting = self.db.start_project(8, 8, "basic", "s", "t", "", True)
        queued, interrupted = self.db.recover()
        self.assertEqual([r["id"] for r in queued], [waiting])
        self.assertEqual([r["id"] for r in interrupted], [running])
        self.assertEqual(self.db.wallet(7), {"pro": 1})
        self.assertTrue(self.db.trial_used(8))  # لسه في الطابور

    def test_review_limit(self):
        pid = self.db.create_project(1, "pro", "s", "t", "", False)
        self.assertEqual([self.db.bump_review(pid) for _ in range(4)], [True, True, True, False])
        self.db.refund_review(pid)
        self.assertTrue(self.db.bump_review(pid))


# ---------------------------------------------------------------- البحث
class FakeAI:
    """بيرد بنصوص جاهزة حسب نوع الطلب."""

    def __init__(self, fail=False):
        self.fail = fail
        self.prompts = []

    async def generate(self, prompt, *, system=None, json_mode=False, grounded=False, **kw):
        self.prompts.append(prompt)
        if self.fail:
            raise ai_mod.AIUnavailable("كل المفاتيح مشغولة")
        P = lambda s: s in prompt  # noqa: E731
        if P("ضع هيكلاً"):
            secs = ["مقدمة", "المفهوم", "الخلفية", "المحاور", "التطبيقات", "التحديات", "الخاتمة والتوصيات"]
            out = json.dumps({"title": "عنوان تجريبي", "sections": [{"title": t, "brief": "ب"} for t in secs]}, ensure_ascii=False)
        elif P("اكتب قسم"):
            return ai_mod.GenResult("**نص** القسم [1] الأول.\n\n# عنوان\nفقرة ثانية تحتوي معلومات مفيدة. " * 6,
                                    [ai_mod.Source("موقع", "https://x.example/a"), ai_mod.Source("موقع2", "https://x.example/a")])
        elif P("أسئلة متوقعة"):
            out = json.dumps({"qa": [{"q": f"سؤال {i}؟", "a": f"إجابة {i}."} for i in range(8)]}, ensure_ascii=False)
        elif P("شرائح"):
            out = json.dumps({"slides": [{"title": f"شريحة {i}", "bullets": ["نقطة 1", "نقطة 2", "نقطة 3"], "notes": "ن"} for i in range(8)]}, ensure_ascii=False)
        elif P("سكريبت كلام"):
            return ai_mod.GenResult("أهلاً بكم.\n\nفقرة العرض.\n\nشكراً لكم.")
        elif P("بوستر"):
            out = json.dumps({"title": "ت", "subtitle": "ع", "blocks": [{"heading": f"م{i}", "text": "نص قصير"} for i in range(6)]}, ensure_ascii=False)
        elif P("5 أفكار"):
            out = json.dumps({"ideas": [f"فكرة {i}" for i in range(5)]}, ensure_ascii=False)
        elif P("قيّم إجابة"):
            out = json.dumps({"score": 7, "feedback": "إجابة جيدة وينقصها مثال."}, ensure_ascii=False)
        elif P("راجع مسودة"):
            return ai_mod.GenResult("✅ نقاط القوة\nجيدة.\n⚠️ نقاط تحتاج تحسين\nأضف أمثلة.")
        else:
            raise AssertionError(f"unexpected prompt: {prompt[:80]}")
        return ai_mod.GenResult(out)


class ResearchTests(unittest.TestCase):
    def test_parse_and_clean(self):
        self.assertEqual(research.parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(research.parse_json('بعض الكلام {"a": [1,2]} وكلام'), {"a": [1, 2]})
        self.assertEqual(research.clean_text("## عنوان\n**مهم** نص [1, 2] هنا\n* بند"), "عنوان\nمهم نص هنا\nبند")

    def test_pipeline_by_package(self):
        for pkg, has_slides, has_poster in (("basic", False, False), ("plus", True, False), ("pro", True, True)):
            spec = ProjectSpec("الفيزياء", "فكرة", pkg)
            steps = []

            async def prog(p, label):
                steps.append(p)

            res = run(research.run_pipeline(FakeAI(), spec, prog))
            self.assertEqual(len(res.sections), 7)
            self.assertNotIn("**", res.sections[0].body)
            self.assertNotIn("[1]", res.sections[0].body)
            self.assertEqual(len(res.sources), 1)  # المكرر اتشال
            self.assertEqual(len(res.qa), 8)
            self.assertEqual(bool(res.slides), has_slides)
            self.assertEqual(bool(res.script), has_slides)
            self.assertEqual(res.poster is not None, has_poster)
            self.assertEqual(steps, sorted(steps))

    def test_outline_fallback_on_garbage(self):
        class Bad(FakeAI):
            async def generate(self, prompt, **kw):
                return ai_mod.GenResult("مش JSON خالص")

        title, items = run(research.build_outline(Bad(), ProjectSpec("م", "موضوعي")))
        self.assertEqual(title, "موضوعي")
        self.assertEqual(items[0].title, "مقدمة")
        self.assertEqual(items[-1].title, "الخاتمة والتوصيات")

    def test_outline_does_not_hide_ai_outage(self):
        with self.assertRaises(ai_mod.AIUnavailable):
            run(research.build_outline(FakeAI(fail=True), ProjectSpec("م", "ف")))

    def test_pipeline_failure_cancels(self):
        with self.assertRaises(ai_mod.AIUnavailable):
            run(research.run_pipeline(FakeAI(fail=True), ProjectSpec("م", "ف", "pro")))


# ---------------------------------------------------------------- الملفات
class BuilderTests(unittest.TestCase):
    def test_build_all_opens_back(self):
        from docx import Document
        from pptx import Presentation

        spec = ProjectSpec("الفيزياء", "فكرة", "pro", "أحمد")
        out = Path(TMP) / "b1"
        files = builders.build_all(sample_result(), spec, out, bot.PACKAGES["pro"].files)
        self.assertEqual(set(files), {"docx", "capsule", "pptx", "script", "poster"})
        self.assertIn("المقدمة" if False else "مقدمة", "\n".join(p.text for p in Document(str(files["docx"])).paragraphs))
        # غلاف + شريحة فاصلة (محتوى العرض) + شرائح المحتوى + خاتمة
        self.assertEqual(len(Presentation(str(files["pptx"])).slides), 8 + 3)
        self.assertGreater(len(builders.read_text_from_file(files["docx"])), 100)

    def test_basic_has_no_extras(self):
        files = builders.build_all(sample_result(False), ProjectSpec("م", "ف", "basic"), Path(TMP) / "b2", bot.PACKAGES["basic"].files)
        self.assertEqual(set(files), {"docx", "capsule"})

    def test_pdf_conversion(self):
        path = builders.build_research_docx(sample_result(False), ProjectSpec("م", "ف"), Path(TMP) / "b3.docx")
        pdf = run(builders.to_pdf(path))
        if pdf is None:
            self.skipTest("LibreOffice مش متاح")
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))


# ---------------------------------------------------------------- البوت (بستابات تيليجرام)
class FakeMsg:
    def __init__(self, chat_id=100, text=""):
        self.chat_id, self.text, self.log, self.deleted = chat_id, text, [], False

    async def reply_text(self, text, **kw):
        self.log.append(("reply", text, kw))
        return FakeMsg(self.chat_id)

    async def edit_text(self, text, **kw):
        self.log.append(("edit", text, kw))

    async def delete(self):
        self.deleted = True


class FakeBot:
    def __init__(self):
        self.sent, self.docs = [], []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text, kw))
        return FakeMsg(chat_id, text)

    async def send_document(self, chat_id, f, filename=None, caption=None):
        f.read(4)
        self.docs.append(filename)


class FakeQuery:
    def __init__(self, uid, data, msg):
        self.data, self.from_user, self.message, self.edits = data, types.SimpleNamespace(id=uid), msg, []
        self.markups = []

    async def answer(self):
        pass

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.edits.append(text)
        self.markups.append(reply_markup)


class Harness:
    """بيجمّع كل أدوات المحاكاة لمستخدم واحد."""

    def __init__(self, uid=50, admin=False, ai=None, shared=None, chat_type="private"):
        self.uid = uid
        self.chat_type = chat_type
        self.bot = FakeBot()
        if shared is None:
            shared = {"db": Database(":memory:"), "ai": ai or FakeAI(), "pool": KeyPool([]),
                      "queue": asyncio.Queue()}
        self.bd = shared
        app = types.SimpleNamespace(bot_data=shared, bot=self.bot)
        self.ctx = types.SimpleNamespace(application=app, user_data={}, args=[])
        self.msg = FakeMsg()
        self.app = app

    def update(self, text=None, data=None):
        u = types.SimpleNamespace(
            effective_user=types.SimpleNamespace(id=self.uid, first_name="أحمد", full_name="أحمد م", username="ahmed"),
            effective_message=self.msg,
            effective_chat=types.SimpleNamespace(send_chat_action=self._noop, type=self.chat_type),
            callback_query=None,
        )
        if text is not None:
            self.msg.text = text
        if data is not None:
            u.callback_query = FakeQuery(self.uid, data, self.msg)
        return u

    async def _noop(self, *a, **k):
        pass

    async def say(self, text):
        await bot.on_text(self.update(text=text), self.ctx)

    async def tap(self, data):
        u = self.update(data=data)
        await bot.on_callback(u, self.ctx)
        return u.callback_query

    def last_reply(self):
        return [x for x in self.msg.log if x[0] == "reply"][-1][1]

    async def run_next_job(self):
        job = self.bd["queue"].get_nowait()
        await bot.process_job(self.app, job)
        return job


class BotFlowTests(unittest.TestCase):
    def _shared_with_code(self, package, qty=1):
        h = Harness()
        [code] = h.bd["db"].create_codes(package, 1, qty)
        return h, code

    def test_full_plus_flow(self):
        async def go():
            h, code = self._shared_with_code("plus")
            await bot.cmd_start(h.update(), h.ctx)
            self.assertIn("أحمد", h.last_reply())
            await h.say(bot.T.BTN_NEW)
            self.assertIn("رصيد", h.last_reply())  # مفيش رصيد لسه
            await h.say(bot.T.BTN_REDEEM)
            await h.say("BK-XXXX-XXXX")
            self.assertEqual(h.last_reply(), bot.T.CODE_BAD)
            await h.say(code)
            self.assertIn("Plus", h.last_reply())
            self.assertEqual(h.bd["db"].wallet(50), {"plus": 1})

            await h.say(bot.T.BTN_NEW)
            await h.tap("subj:0")
            await h.say("ا")  # قصيرة
            self.assertEqual(h.last_reply(), bot.T.TOPIC_SHORT)
            await h.say("تطبيقات الذكاء الاصطناعي في التعليم")
            self.assertEqual(h.ctx.user_data["state"], "names")
            await h.say("أحمد ومحمد")
            q = await h.tap("pkg:plus")
            self.assertIn("ملخص طلبك", q.edits[-1])
            q = await h.tap("go")
            self.assertIn("ترتيبك", q.edits[-1])
            self.assertEqual(h.bd["db"].wallet(50), {})  # الرصيد اتخصم

            await h.say(bot.T.BTN_NEW)
            self.assertEqual(h.last_reply(), bot.T.BUSY)  # مشروع واحد في المرة
            await h.tap("go")  # ضغط مزدوج بعد الإرسال مايعملش مشروع تاني

            job = await h.run_next_job()
            topic = bot.safe_name("تطبيقات الذكاء الاصطناعي في التعليم")
            self.assertEqual(h.bot.docs[0], f"البحث - {topic}.docx")
            self.assertNotIn(topic.split()[-1] + ".", "")  # الاسم مقطوع عند حدود كلمة
            self.assertFalse(topic.endswith(" ال"))
            kinds = " | ".join(h.bot.docs)
            for part in ("كبسولة المناقشة", "العرض التقديمي", "سكريبت العرض"):
                self.assertIn(part, kinds)
            self.assertNotIn("البوستر", kinds)  # Plus مفيهوش بوستر
            self.assertEqual(h.bd["db"].get_project(job.pid)["status"], "done")
            self.assertTrue((Path(TMP) / str(job.pid) / "qa.json").exists())

        run(go())

    def test_pro_practice_and_review(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "pro_max", 1)
            await h.say(bot.T.BTN_NEW)
            await h.tap("subj:1")
            await h.say("فكرة مشروع في الثقافة المالية")
            await h.tap("skipnames")
            await h.tap("pkg:pro_max")
            await h.tap("go")
            job = await h.run_next_job()
            self.assertTrue(any("البوستر" in d for d in h.bot.docs))
            done_kb = h.bot.sent[-2][2]["reply_markup"].args
            self.assertEqual(len(done_kb[0]), 2)
            await h.tap(f"practice:{job.pid}")
            self.assertEqual(h.ctx.user_data["state"], "practice")
            for _ in range(5):
                await h.say("إجابتي بكلامي عن السؤال")
            self.assertIn("متوسط", h.last_reply())
            self.assertNotIn("state", h.ctx.user_data)
            await h.tap(f"review:{job.pid}")
            await h.say("نص المسودة " * 30)
            self.assertTrue(any("نقاط القوة" in x[1] for x in h.msg.log if x[0] == "reply"))
            await h.tap(f"review:{job.pid}")
            self.assertEqual(h.last_reply(), bot.T.REVIEW_LIMIT)
            other = Harness(uid=99, shared=h.bd)
            await other.tap(f"practice:{job.pid}")
            self.assertNotIn("state", other.ctx.user_data)

        run(go())

    def test_failure_refunds_and_notifies(self):
        async def go():
            h = Harness(ai=FakeAI(fail=True))
            h.bd["db"].add_credit(50, "basic", 1)
            bot.config.ADMIN_IDS = {1}
            await h.say(bot.T.BTN_NEW)
            await h.tap("subj:0")
            await h.say("موضوع المشروع هنا")
            await h.tap("skipnames")
            await h.tap("pkg:basic")
            await h.tap("go")
            job = await h.run_next_job()
            self.assertEqual(h.bd["db"].wallet(50), {"basic": 1})  # الرصيد رجع
            self.assertEqual(h.bd["db"].get_project(job.pid)["status"], "failed")
            self.assertTrue(any(c[1] == bot.T.FAILED for c in h.bot.sent))
            self.assertTrue(any(c[0] == 1 for c in h.bot.sent))  # الأدمن اتبلّغ

        run(go())

    def test_trial_once(self):
        async def go():
            h = Harness()
            await h.say(bot.T.BTN_TRIAL)
            await h.tap("subj:0")
            await h.say("موضوع تجريبي للمشروع")
            await h.tap("go")
            await h.run_next_job()
            self.assertTrue(any("هيكل البحث" in c[1] for c in h.bot.sent))
            self.assertEqual(h.bot.docs, [])  # رسالة نصية بس
            await h.say(bot.T.BTN_TRIAL)
            self.assertEqual(h.last_reply(), bot.T.TRIAL_USED)

        run(go())

    def test_code_bruteforce_throttle(self):
        async def go():
            h = Harness()
            await h.say(bot.T.BTN_REDEEM)
            for _ in range(5):
                await h.say("BK-AAAA-AAAA")
            await h.say("BK-AAAA-AAAA")
            self.assertEqual(h.last_reply(), bot.T.CODE_THROTTLE)

        run(go())

    def test_admin_commands(self):
        async def go():
            bot.config.ADMIN_IDS = {1}
            admin = Harness(uid=1)
            admin.ctx.args = ["pro", "3", "2"]
            await bot.cmd_gen(admin.update(), admin.ctx)
            self.assertEqual(admin.last_reply().count("<code>BK-"), 3)
            user = Harness(uid=2, shared=admin.bd)
            user.ctx.args = ["pro", "1"]
            await bot.cmd_gen(user.update(), user.ctx)  # مش أدمن → تجاهل
            self.assertEqual(admin.bd["db"].stats()["codes_total"], 3)
            admin.ctx.args = ["2", "basic", "4"]
            await bot.cmd_grant(admin.update(), admin.ctx)
            self.assertEqual(admin.bd["db"].wallet(2), {"basic": 4})

        run(go())

    def test_ideas_flow(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "basic", 1)
            await h.say(bot.T.BTN_NEW)
            await h.tap("subj:2")
            q = await h.tap("idea")
            self.assertIn("فكرة 0", q.edits[-1])
            await h.tap("ideapick:1")
            self.assertEqual(h.ctx.user_data["draft"]["topic"], "فكرة 1")
            self.assertEqual(h.ctx.user_data["state"], "names")

        run(go())

    def test_split_and_helpers(self):
        parts = bot.split_text(("ا" * 100 + "\n\n") * 50, limit=1000)
        self.assertTrue(all(len(p) <= 1000 for p in parts))
        self.assertEqual(bot.safe_name('a/b:c*"d'), "a b c d")
        self.assertEqual(bot.safe_name("كلمة " * 10, 12), "كلمة كلمة")
        self.assertEqual(bot.redact("key AIzaSyA1234567890123456789012345 x"), "key [key] x")


# ---------------------------------------------------------------- المميزات الجديدة
async def _order(h, subject=0, package="basic", lang=None, theme=None):
    h.bd["db"].add_credit(h.uid, package, 1)
    await h.say(bot.T.BTN_NEW)
    await h.tap(f"subj:{subject}")
    if lang:
        await h.tap(f"lang:{lang}")
    await h.say("موضوع المشروع هنا")
    await h.tap("skipnames")
    await h.tap(f"pkg:{package}")
    if theme:
        await h.tap(f"theme:{theme}")
    await h.tap("go")


class NewFeatureTests(unittest.TestCase):
    def test_old_database_is_migrated_without_data_loss(self):
        import sqlite3

        import db as db_mod

        path = str(Path(tempfile.mkdtemp()) / "old.db")
        old = sqlite3.connect(path)
        old.executescript(db_mod.SCHEMA)
        old.execute("INSERT INTO wallet VALUES(5,'pro',3)")
        old.execute("INSERT INTO projects(tg_id,package,subject,topic,names,created_at) VALUES(5,'pro','s','t','','x')")
        old.commit()
        old.close()
        db = Database(path)
        self.assertEqual(db.wallet(5), {"pro": 3})
        queued, _ = db.recover()
        job = bot.job_from_row(queued[0])
        self.assertEqual((job.chat_id, job.spec.lang, job.spec.theme), (5, "ar", "navy"))
        Database(path)  # فتحها تاني مايكسرش حاجة

    def test_refund_happens_only_once(self):
        db = Database(":memory:")
        db.add_credit(1, "plus", 1)
        pid = db.start_project(1, 1, "plus", "s", "t", "", False)
        self.assertIsNone(db.start_project(1, 1, "plus", "s", "t", "", False))
        self.assertFalse(db.cancel_queued(pid, 999))  # مش صاحبه
        self.assertTrue(db.cancel_queued(pid, 1))
        self.assertFalse(db.cancel_queued(pid, 1))
        self.assertFalse(db.fail_and_refund(pid, "x"))
        self.assertEqual(db.wallet(1), {"plus": 1})

    def test_cancelled_job_is_not_executed(self):
        async def go():
            h = Harness()
            await _order(h)
            await h.tap("drop:1")
            await h.run_next_job()
            self.assertEqual((h.bot.sent, h.bot.docs), ([], []))
            self.assertEqual(h.bd["db"].wallet(50), {"basic": 1})

        run(go())

    def test_delivery_failure_keeps_files_and_allows_resend(self):
        async def go():
            h = Harness()
            await _order(h)
            good = h.bot.send_document

            async def broken(*a, **k):
                raise bot.TelegramError("network")

            h.bot.send_document = broken
            with mock.patch("jobs.asyncio.sleep", new=mock.AsyncMock()):
                job = await h.run_next_job()
            self.assertEqual(h.bd["db"].get_project(job.pid)["status"], "done")
            self.assertEqual(h.bd["db"].wallet(50), {})
            self.assertEqual(h.bot.sent[-1][1], bot.T.SEND_FAILED)
            h.bot.send_document = good
            await h.say(bot.T.BTN_PROJECTS)
            await h.tap(f"proj:{job.pid}")
            await h.tap(f"resend:{job.pid}")
            self.assertTrue(h.bot.docs)
            other = Harness(uid=77, shared=h.bd)
            await other.tap(f"resend:{job.pid}")
            self.assertEqual(other.bot.docs, [])

        run(go())

    def test_foreign_language_and_theme(self):
        async def go():
            from docx import Document
            from pptx import Presentation

            h = Harness()
            await _order(h, subject=bot.SUBJECTS.index("اللغة الأجنبية الأولى"), package="plus",
                         lang="en", theme="emerald")
            job = await h.run_next_job()
            self.assertEqual((job.spec.lang, job.spec.theme), ("en", "emerald"))
            self.assertTrue(any("الإنجليزية" in p for p in h.bd["ai"].prompts))
            doc = Document(str(bot.project_dir(job.pid) / "research.docx"))
            self.assertIn("Table of Contents", [p.text for p in doc.paragraphs])
            # المادة بتتكتب في شريط الغلاف (جدول) — فبندوّر في نص المستند كله
            self.assertIn("Subject: First Foreign Language", _doc_text(doc))
            self.assertNotIn("<w:bidi/>", doc.styles["Normal"].element.xml)
            prs = Presentation(str(bot.project_dir(job.pid) / "presentation.pptx"))
            xml = "".join(sh.text_frame._txBody.xml for sl in prs.slides for sh in sl.shapes if sh.has_text_frame
                          and sh.text_frame.text)
            self.assertIn('rtl="0"', xml)
            self.assertNotIn('rtl="1"', xml)

        run(go())

    def test_ideas_daily_quota(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "basic", 1)
            for _ in range(6):
                await h.say(bot.T.BTN_NEW)
                await h.tap("subj:0")
                for _ in range(3):
                    await h.tap("idea")
            self.assertEqual(sum("5 أفكار" in p for p in h.bd["ai"].prompts), bot.IDEAS_PER_DAY)

        run(go())

    def test_ban_deeplink_rating_and_admin_tools(self):
        async def go():
            bot.config.ADMIN_IDS = {1}
            admin_h = Harness(uid=1)
            db = admin_h.bd["db"]
            [code, spare] = db.create_codes("basic", 2)
            user = Harness(uid=50, shared=admin_h.bd)
            user.ctx.args = [code]
            await bot.cmd_start(user.update(), user.ctx)
            self.assertEqual(db.wallet(50), {"basic": 1})

            admin_h.ctx.args = [spare]
            await bot.admin.cmd_revoke(admin_h.update(), admin_h.ctx)
            self.assertIsNone(db.redeem_code(60, spare))

            admin_h.ctx.args = ["50"]
            await bot.admin.cmd_ban(admin_h.update(), admin_h.ctx)
            await user.say(bot.T.BTN_NEW)
            self.assertEqual(user.last_reply(), bot.T.BANNED)
            await bot.admin.cmd_unban(admin_h.update(), admin_h.ctx)

            pid = db.start_project(50, 100, "basic", "s", "t", "", False)
            await user.tap(f"rate:{pid}:5")
            self.assertEqual(db.stats()["rating_count"], 0)  # لسه ماخلصش
            db.set_status(pid, "done")
            await user.tap(f"rate:{pid}:5")
            await user.tap(f"rate:{pid}:9")
            self.assertEqual(db.stats()["rating_avg"], 5.0)
            await bot.admin.cmd_stats(admin_h.update(), admin_h.ctx)
            self.assertIn("5.0/5", admin_h.last_reply())
            await bot.admin.cmd_user(admin_h.update(), admin_h.ctx)
            self.assertIn("ahmed", admin_h.last_reply())

            admin_h.msg.text = "/broadcast سطر\nسطر تاني"
            await bot.admin.cmd_broadcast(admin_h.update(), admin_h.ctx)
            await user.tap("bc:yes")  # مش أدمن
            self.assertNotIn("broadcast_task", admin_h.bd)
            await admin_h.tap("bc:yes")
            await admin_h.bd["broadcast_task"]
            self.assertIn((50, "سطر\nسطر تاني"), [(c, t) for c, t, _ in admin_h.bot.sent])

            await bot.admin.cmd_backup(admin_h.update(), admin_h.ctx)
            self.assertTrue(admin_h.bot.docs[-1].endswith(".db"))

        run(go())


# ---------------------------------------------------------------- التصليبات الجديدة
class PrivateCallbackTests(unittest.TestCase):
    def test_callback_outside_private_chat_is_ignored(self):
        async def go():
            h = Harness(chat_type="group")
            q = await h.tap("subj:0")
            self.assertEqual(q.edits, [])  # مفيش أي رد في الجروب
            self.assertEqual(h.msg.log, [])
            self.assertNotIn("draft", h.ctx.user_data)

        run(go())

    def test_callback_in_private_chat_still_works(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "basic", 1)
            await h.say(bot.T.BTN_NEW)
            q = await h.tap("subj:0")
            self.assertTrue(q.edits)

        run(go())

    def test_project_callbacks_check_ownership(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "basic", 1)
            pid = h.bd["db"].start_project(50, 50, "basic", "م", "موضوع", "", False)
            other = Harness(uid=77, shared=h.bd)
            await other.tap(f"proj:{pid}")
            await other.tap(f"drop:{pid}")
            await other.tap(f"resend:{pid}")
            self.assertEqual(other.msg.log, [])
            self.assertEqual(other.bot.docs, [])
            self.assertEqual(h.bd["db"].get_project(pid)["status"], "queued")  # مشروع حد تاني ما اتلغاش

        run(go())


class GeminiDeadlineTests(unittest.TestCase):
    @staticmethod
    def _always(code, msg="quota"):
        exc = type("E", (Exception,), {"code": code})(msg)

        async def call(*a, **k):
            raise exc

        return call

    def test_deadline_stops_repeated_429(self):
        pool = KeyPool(["k1"], base_cooldown=0.01)
        c = ai_mod.GeminiClient(pool, "m", max_wait=1, max_calls=10_000)
        c._call = self._always(429)
        started = time.monotonic()
        with self.assertRaises(ai_mod.AIUnavailable):
            run(c.generate("x"))
        self.assertLess(time.monotonic() - started, 4)  # مالقاش يلف بعد الميعاد

    def test_total_attempts_are_capped(self):
        pool = KeyPool(["k1"], base_cooldown=0.0)
        c = ai_mod.GeminiClient(pool, "m", max_wait=60, max_calls=5)
        calls = []

        async def call(*a, **k):
            calls.append(1)
            raise type("E", (Exception,), {"code": 429})("quota")

        c._call = call
        with self.assertRaises(ai_mod.AIError):
            run(c.generate("x"))
        self.assertEqual(len(calls), 5)


class DocxHardeningTests(unittest.TestCase):
    def test_decompression_bomb_is_rejected_before_parsing(self):
        import zipfile

        path = Path(TMP) / "bomb.docx"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            with zf.open("word/document.xml", "w") as f:
                for _ in range(45):  # 45 ميجا أصفار بتتضغط في كيلوبايتات
                    f.write(b"\0" * (1024 * 1024))
        self.assertLess(path.stat().st_size, 1024 * 1024)
        with self.assertRaises(ValueError):
            builders.check_docx_archive(path)
        with mock.patch.object(builders, "Document") as doc:
            with self.assertRaises(ValueError):
                builders.read_text_from_file(path)
            doc.assert_not_called()  # python-docx مالمسش الملف

    def test_too_many_entries_rejected(self):
        import zipfile

        path = Path(TMP) / "many.docx"
        with zipfile.ZipFile(path, "w") as zf:
            for i in range(2000):
                zf.writestr(f"f{i}.xml", "x")
        with self.assertRaises(ValueError):
            builders.check_docx_archive(path)

    def test_broken_zip_rejected(self):
        path = Path(TMP) / "broken.docx"
        path.write_bytes(b"not a zip at all")
        with self.assertRaises(ValueError):
            builders.check_docx_archive(path)


class OutputValidationTests(unittest.TestCase):
    class _Empty(FakeAI):
        async def generate(self, prompt, *, system=None, json_mode=False, grounded=False, **kw):
            if "اكتب قسم" in prompt:
                self.prompts.append(prompt)
                return ai_mod.GenResult("نص قصير جداً.")
            return await super().generate(prompt, system=system, json_mode=json_mode, grounded=grounded, **kw)

    def test_empty_section_fails_with_reason(self):
        ai = self._Empty()
        with self.assertRaises(ValueError) as cm:
            run(research.run_pipeline(ai, ProjectSpec("الفيزياء", "فكرة", "basic")))
        self.assertIn("too short", str(cm.exception))
        self.assertGreaterEqual(sum("اكتب قسم" in p for p in ai.prompts), 2)  # حاول تاني قبل الفشل

    def test_qa_needs_enough_pairs(self):
        class FewQA(FakeAI):
            async def generate(self, prompt, *, system=None, json_mode=False, grounded=False, **kw):
                if "أسئلة متوقعة" in prompt:
                    return ai_mod.GenResult(json.dumps({"qa": [{"q": "سؤال واحد؟", "a": "إجابة"}]}, ensure_ascii=False))
                return await super().generate(prompt, system=system, json_mode=json_mode, grounded=grounded, **kw)

        with self.assertRaises(ValueError):
            run(research.make_qa(FewQA(), ProjectSpec("م", "ف"), "عنوان", "ملخص"))

    def test_slides_and_poster_need_enough_items(self):
        class Thin(FakeAI):
            async def generate(self, prompt, *, system=None, json_mode=False, grounded=False, **kw):
                if "شرائح" in prompt:
                    return ai_mod.GenResult(json.dumps({"slides": [{"title": "شريحة", "bullets": ["نقطة", "تانية"]}]},
                                                       ensure_ascii=False))
                if "بوستر" in prompt:
                    return ai_mod.GenResult(json.dumps({"title": "ت", "blocks": [{"heading": "م", "text": "نص"}]},
                                                       ensure_ascii=False))
                return await super().generate(prompt, system=system, json_mode=json_mode, grounded=grounded, **kw)

        spec = ProjectSpec("م", "ف")
        with self.assertRaises(ValueError):
            run(research.make_slides(Thin(), spec, "عنوان", "ملخص"))
        with self.assertRaises(ValueError):
            run(research.make_poster(Thin(), spec, "عنوان", "ملخص"))

    def test_outline_drops_broken_entries_only(self):
        class Mixed(FakeAI):
            async def generate(self, prompt, *, system=None, json_mode=False, grounded=False, **kw):
                if "ضع هيكلاً" in prompt:
                    secs = [{"title": f"قسم {i}", "brief": "ب"} for i in range(6)]
                    secs.insert(2, "مش قاموس")  # عنصر بايظ
                    secs.insert(3, {"brief": "بدون عنوان"})
                    return ai_mod.GenResult(json.dumps({"title": "عنوان البحث", "sections": secs}, ensure_ascii=False))
                return await super().generate(prompt, system=system, json_mode=json_mode, grounded=grounded, **kw)

        title, items = run(research.build_outline(Mixed(), ProjectSpec("م", "ف")))
        self.assertEqual(title, "عنوان البحث")
        self.assertEqual(len(items), 6)  # العنصرين البايظين اتشالوا والباقي اتحفظ


class DeliveryStatusTests(unittest.TestCase):
    def test_partial_delivery_is_recorded_and_resendable(self):
        async def go():
            h = Harness()
            await _order(h)
            good = h.bot.send_document
            seen = []

            async def flaky(chat_id, f, filename=None, caption=None):
                f.read(4)
                if filename not in seen:
                    seen.append(filename)
                if len(seen) >= 2 and filename == seen[1]:  # ملف واحد بس بيفشل (حتى بعد إعادة المحاولة)
                    raise bot.TelegramError("network")
                h.bot.docs.append(filename)

            h.bot.send_document = flaky
            with mock.patch("jobs.asyncio.sleep", new=mock.AsyncMock()):
                job = await h.run_next_job()
            db = h.bd["db"]
            self.assertEqual(db.get_project(job.pid)["status"], "done")
            status = db.delivery(job.pid)
            self.assertGreaterEqual(len(status), 2)
            self.assertEqual(sum(v == "failed" for v in status.values()), 1)
            self.assertEqual(sum(v == "sent" for v in status.values()), len(status) - 1)
            self.assertEqual(h.bot.sent[-1][1], bot.T.SEND_FAILED)
            button = h.bot.sent[-1][2]["reply_markup"].args[0][0][0]  # زرار إعادة الإرسال
            self.assertEqual(button.kwargs["callback_data"], f"resend:{job.pid}")

            h.bot.send_document = good  # المشكلة اتصلحت: الإعادة بتكمّل الباكدج
            await h.say(bot.T.BTN_PROJECTS)
            await h.tap(f"proj:{job.pid}")
            await h.tap(f"resend:{job.pid}")
            self.assertEqual(set(db.delivery(job.pid).values()), {"sent"})
            self.assertEqual(h.last_reply(), bot.T.DONE)  # الباكدج كمل، والطالب عرف

        run(go())


class PdfReapTests(unittest.TestCase):
    def test_killed_process_is_reaped(self):
        class FakeProc:
            def __init__(self):
                self.killed = self.reaped = False

            async def communicate(self):
                await asyncio.sleep(10)  # بيتعلّق لحد الميعاد

            def kill(self):
                self.killed = True

            async def wait(self):
                self.reaped = True
                return 0

        proc = FakeProc()

        async def fake_exec(*a, **k):
            return proc

        with mock.patch("asyncio.create_subprocess_exec", new=fake_exec):
            out = run(builders.to_pdf(Path(TMP) / "x.docx", timeout=0.05))
        self.assertIsNone(out)
        self.assertTrue(proc.killed)
        self.assertTrue(proc.reaped)  # اتستنى بعد القتل، مفيش zombie


class StorageTests(unittest.TestCase):
    def test_wal_and_busy_timeout_are_on(self):
        path = str(Path(tempfile.mkdtemp()) / "wal.db")
        db = Database(path)
        self.assertEqual(db.conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        self.assertEqual(db.conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)

    def test_user_locks_are_bounded(self):
        bot._user_locks.clear()
        for uid in range(bot.USER_LOCKS_MAX + 50):
            bot._user_lock(uid)
        self.assertLessEqual(len(bot._user_locks), bot.USER_LOCKS_MAX)
        self.assertIn(bot.USER_LOCKS_MAX + 49, bot._user_locks)  # الأحدث موجود
        bot._user_locks.clear()

    def test_code_throttle_survives_restart(self):
        async def go():
            h = Harness()
            await h.say(bot.T.BTN_REDEEM)
            for _ in range(5):
                await h.say("BK-AAAA-AAAA")
            self.assertEqual(h.bd["db"].throttle_count(50, "code", 0), 5)
            restarted = Harness(shared=h.bd)  # نفس القاعدة، ذاكرة جديدة
            await restarted.say(bot.T.BTN_REDEEM)
            await restarted.say("BK-AAAA-AAAA")
            self.assertEqual(restarted.last_reply(), bot.T.CODE_THROTTLE)

        run(go())

    def test_idea_quota_is_stored_in_db(self):
        async def go():
            h = Harness()
            h.bd["db"].add_credit(50, "basic", 1)
            await h.say(bot.T.BTN_NEW)
            await h.tap("subj:0")
            await h.tap("idea")
            self.assertEqual(h.bd["db"].throttle_count(50, "idea", 0), 1)

        run(go())


# ---------------------------------------------------------------- نظام التصميم
def _luma(hexcolor: str) -> float:
    r, g, b = (int(hexcolor[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _slide_text(slide) -> str:
    return "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)


def _part_text(part) -> str:
    parts = [p.text for p in part.paragraphs]
    for table in part.tables:
        for row in table.rows:
            for cell in row.cells:
                parts += [p.text for p in cell.paragraphs]
    return "\n".join(parts)


class DesignSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = ProjectSpec("الفيزياء", "فكرة", "pro", "أحمد سعيد")
        cls.res = sample_result()
        cls.files = builders.build_all(cls.res, cls.spec, Path(TMP) / "design", bot.PACKAGES["pro"].files)

    def test_palettes_are_complete_and_readable(self):
        for key, th in builders.THEMES.items():
            for field in ("primary", "accent", "tint1", "tint2", "ink", "muted", "rule", "deep", "veil"):
                self.assertRegex(getattr(th, field), r"^[0-9A-F]{6}$", f"{key}.{field}")
            self.assertNotEqual(th.primary, th.accent, key)
            self.assertLess(_luma(th.ink), 0.35, f"{key} نص المتن لازم يكون غامق")
            self.assertGreater(_luma(th.tint1), 0.85, key)
            self.assertGreater(_luma(th.tint2), 0.85, key)

    def test_type_scale_is_ordered(self):
        s = builders.SCALE
        self.assertGreater(s.cover_title, s.h1)
        self.assertGreater(s.h1, s.h2)
        self.assertGreater(s.h2, s.body)
        self.assertGreater(s.body, s.source)
        self.assertGreater(s.source, s.caption)
        self.assertTrue(1.4 <= s.line <= 1.5)

    def test_colour_helpers(self):
        self.assertEqual(builders._mix("000000", "FFFFFF", 0.5), "808080")
        self.assertEqual(builders._shade("808080", -1.0), "000000")
        self.assertEqual(builders._hex("#1f3a5f"), "1F3A5F")

    def test_docx_page_setup_and_arabic_fonts(self):
        from docx import Document
        doc = Document(str(self.files["docx"]))
        sec = doc.sections[1]  # الغلاف قسم لوحده
        self.assertAlmostEqual(sec.page_width.cm, 21, places=1)
        self.assertAlmostEqual(sec.page_height.cm, 29.7, places=1)
        self.assertAlmostEqual(sec.left_margin.cm, 2.5, places=1)
        self.assertAlmostEqual(sec.right_margin.cm, 2.5, places=1)
        normal = doc.styles["Normal"]
        self.assertAlmostEqual(normal.paragraph_format.line_spacing, 1.5, places=2)
        self.assertIn(builders.FONT_BODY, normal.element.xml)
        self.assertIn("<w:bidi/>", normal.element.xml)  # عربي RTL

    def test_cover_has_bands_and_identity(self):
        from docx import Document
        doc = Document(str(self.files["docx"]))
        self.assertAlmostEqual(doc.sections[0].top_margin.cm, 0, places=1)  # شريط بعرض الصفحة
        text = _doc_text(doc)
        for expected in ("إعداد: أحمد سعيد", "العام الدراسي", "المدرسة", "مادة: الفيزياء"):
            self.assertIn(expected, text)
        # الشريط والزخرفة مرسومين بأشكال OOXML (مفيش صور)
        self.assertGreaterEqual(doc.element.body.xml.count("<w:drawing>"), 10)

    def test_toc_links_to_section_bookmarks(self):
        from docx import Document
        doc = Document(str(self.files["docx"]))
        xml = doc.element.body.xml
        self.assertEqual(xml.count("PAGEREF sec"), len(self.res.sections) + 1)  # + المراجع
        self.assertIn(f"PAGEREF sec{len(self.res.sections) + 1}", xml)  # إحالة المراجع
        self.assertIn('w:name="sec1"', xml)
        self.assertEqual(xml.count("<w:bookmarkStart"), len(self.res.sections) + 1)

    def test_header_and_footer_have_subject_and_page_fields(self):
        from docx import Document
        doc = Document(str(self.files["docx"]))
        sec = doc.sections[1]
        self.assertIn("مادة: الفيزياء", _part_text(sec.header))
        footer_xml = sec.footer._element.xml
        self.assertIn('w:instr=" PAGE "', footer_xml)
        self.assertIn('w:instr=" NUMPAGES "', footer_xml)

    def test_poster_is_a4_with_numbered_blocks(self):
        from docx import Document
        doc = Document(str(self.files["poster"]))
        sec = doc.sections[0]
        self.assertAlmostEqual(sec.page_width.cm, 21, places=1)
        self.assertAlmostEqual(sec.page_height.cm, 29.7, places=1)
        text = _doc_text(doc)
        for i in range(1, len(self.res.poster.blocks) + 1):
            self.assertIn(f"{i:02d}", text)
        self.assertIn("العام الدراسي", text)

    def test_pptx_is_16_9_with_dividers_and_numbers(self):
        from pptx import Presentation
        prs = Presentation(str(self.files["pptx"]))
        self.assertAlmostEqual(prs.slide_width / prs.slide_height, 16 / 9, places=2)
        self.assertEqual(len(prs.slides), len(self.res.slides) + 3)
        texts = [_slide_text(s) for s in prs.slides]
        self.assertIn("محتوى العرض", texts[1])       # شريحة فاصلة
        self.assertIn("شكراً لحسن استماعكم", texts[-1])  # خاتمة
        self.assertIn(f"3 / {len(self.res.slides) + 3}", texts[2])  # رقم الشريحة

    def test_pptx_text_fits_its_box(self):
        from pptx import Presentation
        prs = Presentation(str(self.files["pptx"]))
        for idx, slide in enumerate(prs.slides):
            for shp in slide.shapes:
                if not shp.has_text_frame:
                    continue
                paras = [p for p in shp.text_frame.paragraphs if p.runs]
                if len(paras) < 2:  # صناديق النقاط بس
                    continue
                texts = ["".join(r.text for r in p.runs) for p in paras]
                size = max(r.font.size.pt for p in paras for r in p.runs if r.font.size)
                needed = builders._text_height(texts, shp.width / 914400, size, 14)
                self.assertLessEqual(needed, (shp.height / 914400) * 72, f"شريحة {idx}: النص طالع برّه الصندوق")

    def test_fit_size_shrinks_with_more_text(self):
        short = ["نقطة قصيرة"]
        long_text = ["نقطة طويلة تحتاج مساحة أكبر للعرض " * 6] * 6
        self.assertGreaterEqual(builders.fit_size(short, 11, 4.2), builders.fit_size(long_text, 11, 4.2))

    def test_lead_split_extracts_key_sentence(self):
        sentence = "الذكاء الاصطناعي فرع من علوم الحاسب يهتم ببناء أنظمة قادرة على أداء مهام ذهنية معقدة."
        lead, rest = builders._lead_split(sentence + " وهذا ما سنشرحه بالتفصيل في الأجزاء التالية.")
        self.assertEqual(lead, sentence)
        self.assertTrue(rest.startswith("وهذا"))
        self.assertIsNone(builders._lead_split("جملة قصيرة.")[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
