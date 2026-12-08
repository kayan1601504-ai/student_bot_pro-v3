"""اختبارات الباقات الأربعة: الأسعار، محتوى كل باقة، تعديل الغلاف، ملف الجلسات، التذكير، الموقع والـ QR."""
import json
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_core as core  # بيركّب ستابات تيليجرام
from test_core import FakeAI, Harness, _order, bot, run  # noqa: F401

import jobs
import packages
import reminders
import research
import texts as T
import webpage
from db import Database
from models import ProjectSpec

P = packages.PACKAGES


class PackageTests(unittest.TestCase):
    def test_four_packages_in_order_with_prices(self):
        self.assertEqual(packages.ORDER, ["basic", "plus", "pro", "pro_max"])
        self.assertEqual([P[k].price for k in packages.ORDER], [35, 99, 140, 180])
        self.assertEqual(P["basic"].name, "باقة الورق (Basic)")
        self.assertEqual(P["pro"].badge, "الأكثر طلباً")

    def test_prices_come_from_env(self):
        import importlib
        with mock.patch.dict("os.environ", {"PRICE_PRO_MAX": "199", "PRICE_BASIC": "40"}):
            mod = importlib.reload(packages)
            try:
                self.assertEqual(mod.PACKAGES["pro_max"].price, 199)
                self.assertEqual(mod.PACKAGES["basic"].price, 40)
            finally:
                importlib.reload(packages)

    def test_package_contents_match_the_offer(self):
        self.assertEqual(P["basic"].files, frozenset({"docx", "pdf", "capsule", "capsule_pdf"}))
        self.assertIn("pptx", P["plus"].files)
        self.assertIn("script", P["plus"].files)
        self.assertIn("study", P["pro"].files)
        self.assertTrue(P["pro"].reminder)
        self.assertIn("cover_print", P["pro_max"].files)
        self.assertIn("poster_print", P["pro_max"].files)
        self.assertTrue(P["pro_max"].sources_page)
        self.assertEqual(P["pro_max"].review_limit, 1)
        self.assertFalse(P["basic"].review)
        self.assertTrue(P["pro"].practice)

    def test_package_text_lists_every_promise(self):
        text = T.packages_text()
        for needle in ("باقة الورق (Basic)", "Plus", "Pro", "Pro Max", "35", "99", "140", "180",
                       "تعديل واحد مجاني على الغلاف", "6 جلسات", "تذكير شهري", "45 ثانية"):
            self.assertIn(needle, text)


class StudyZipTests(unittest.TestCase):
    def test_six_sessions_inside_the_zip(self):
        from sample_data import sample_result
        from study import SESSIONS, build_study_zip, make_sessions

        res, spec = sample_result(), ProjectSpec("اللغة العربية", "موضوع", "pro")
        sessions = make_sessions(res)
        self.assertEqual(len(sessions), SESSIONS)
        for s in sessions:
            self.assertTrue(s.goal and s.topics and s.points and s.questions and s.plan)

        zp = build_study_zip(res, spec, Path(tempfile.mkdtemp()))
        with zipfile.ZipFile(zp) as zf:
            names = zf.namelist()
        self.assertEqual([n for n in names if n.startswith("docx/")],
                         [f"docx/session-{i}.docx" for i in range(1, 7)])

    def test_pro_job_produces_study_zip_with_site(self):
        async def go():
            h = Harness()
            await _order(h, package="pro")
            job = await h.run_next_job()
            folder = jobs.project_dir(job.pid)
            self.assertTrue((folder / "study_sessions.zip").exists())
            self.assertTrue((folder / "site.html").exists())
            with zipfile.ZipFile(folder / "study_sessions.zip") as zf:
                names = zf.namelist()
            self.assertIn("site/site.html", names)
            self.assertEqual(len([n for n in names if n.startswith("docx/")]), 6)
            self.assertFalse((folder / "qr.png").exists())  # مفيش SITE_BASE_URL = مفيش QR
            self.assertIn("ملف المذاكرة (6 جلسات)", " | ".join(h.bot.docs))

        run(go())


class CoverEditTests(unittest.TestCase):
    def setUp(self):
        import shutil
        shutil.rmtree(jobs.project_dir(1), ignore_errors=True)

    def test_cover_edit_once_and_free(self):
        async def go():
            h = Harness()
            await _order(h, package="basic")
            job = await h.run_next_job()
            wallet_before = h.bd["db"].wallet(h.uid)
            h.bot.docs.clear()
            await h.tap(f"cover:{job.pid}")
            self.assertEqual(h.ctx.user_data["state"], "cover")
            await h.say("أحمد سعيد — مروان عبد الله")
            self.assertEqual(h.last_reply(), T.COVER_DONE)
            self.assertTrue(h.bot.docs)  # الملفات اتبعتت تاني بالأسماء الجديدة
            self.assertEqual(h.bd["db"].wallet(h.uid), wallet_before)  # مفيش خصم
            self.assertEqual(h.bd["db"].get_project(job.pid)["names"], "أحمد سعيد — مروان عبد الله")
            h.bot.docs.clear()
            await h.tap(f"cover:{job.pid}")
            self.assertEqual(h.last_reply(), T.COVER_LIMIT)
            self.assertEqual(h.bot.docs, [])

        run(go())

    def test_cover_edit_refunds_when_rebuild_fails(self):
        async def go():
            h = Harness()
            await _order(h, package="basic")
            job = await h.run_next_job()
            with mock.patch.object(bot, "rebuild_with_names", mock.AsyncMock(return_value=False)):
                await h.tap(f"cover:{job.pid}")
                await h.say("اسم جديد للغلاف")
            self.assertEqual(h.last_reply(), T.COVER_FAIL)
            self.assertEqual(h.bd["db"].get_project(job.pid)["cover_edits"], 0)

        run(go())


class ReminderTests(unittest.TestCase):
    def setUp(self):
        import shutil
        shutil.rmtree(jobs.project_dir(1), ignore_errors=True)

    def test_pro_delivery_schedules_a_reminder_a_month_out(self):
        async def go():
            h = Harness()
            await _order(h, package="pro")
            job = await h.run_next_job()
            row = h.bd["db"].reminder_for(job.pid)
            self.assertIsNotNone(row)
            self.assertEqual(row["status"], "pending")
            due = datetime.fromisoformat(row["due_at"])
            days = (due - datetime.now(timezone.utc)).total_seconds() / 86400
            self.assertAlmostEqual(days, bot.config.REMINDER_DAYS, delta=1)
            self.assertTrue(json.loads(row["payload"]))

        run(go())

    def test_basic_has_no_reminder(self):
        async def go():
            h = Harness()
            await _order(h, package="basic")
            job = await h.run_next_job()
            self.assertIsNone(h.bd["db"].reminder_for(job.pid))

        run(go())

    def test_reminder_survives_restart_and_is_sent_once(self):
        path = str(Path(tempfile.mkdtemp()) / "bot.db")
        db = Database(path)
        db.add_credit(7, "pro", 1)
        pid = db.start_project(7, 7, "pro", "s", "t", "", False)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
        self.assertTrue(db.schedule_reminder(pid, 7, 7, past, json.dumps([{"q": "س", "a": "ج"}])))
        self.assertFalse(db.schedule_reminder(pid, 7, 7, past, "[]"))

        class Bot:
            def __init__(self):
                self.sent = []

            async def send_message(self, chat_id, text, **kw):
                self.sent.append((chat_id, text))

        fresh = Database(path)  # إعادة تشغيل: نفس القاعدة من الأول
        fake = Bot()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows = fresh.due_reminders(now)
        self.assertEqual(len(rows), 1)
        self.assertEqual(run(reminders.send_reminder(fake, fresh, rows[0])), "sent")
        self.assertEqual(fake.sent[0][1], T.REMINDER)
        self.assertEqual(fresh.due_reminders(now), [])

    def test_blocked_user_marks_the_reminder_blocked(self):
        db = Database(":memory:")
        db.schedule_reminder(1, 7, 7, "2020-01-01T00:00:00+00:00", "[]")
        row = db.due_reminders("2030-01-01T00:00:00+00:00")[0]

        class Bot:
            async def send_message(self, *a, **k):
                raise core.sys.modules["telegram.error"].Forbidden("bot was blocked by the user")

        self.assertEqual(run(reminders.send_reminder(Bot(), db, row)), "blocked")
        self.assertEqual(db.get_reminder(row["id"])["status"], "blocked")


class SiteAndQrTests(unittest.TestCase):
    def test_site_is_one_file_without_external_requests(self):
        from sample_data import sample_result
        html = webpage.build_site(sample_result(), ProjectSpec("اللغة العربية", "موضوع", "pro"))
        self.assertIn("<!doctype html>", html.lower())
        for bad in ("http://", "https://cdn", "<script src", 'link rel="stylesheet"'):
            self.assertNotIn(bad, html)
        self.assertIn('dir="rtl"', html)
        self.assertIn('id="quiz"', html)
        self.assertIn("اختبر نفسك", html)
        self.assertIn("function pick", html)
        self.assertIn('id="score"', html)

    def test_qr_encodes_the_project_link(self):
        self.assertEqual(webpage.site_url("", 5), "")
        self.assertEqual(webpage.site_url("https://x.example/s/", 5), "https://x.example/s/5")
        path = Path(tempfile.mkdtemp()) / "qr.png"
        webpage.qr_png("https://x.example/s/5", path)
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(data), 200)

    def test_qr_is_built_only_when_base_url_is_set(self):
        async def go():
            h = Harness()
            await _order(h, package="pro")
            with mock.patch.object(bot.config, "SITE_BASE_URL", "https://x.example/s"):
                job = await h.run_next_job()
            folder = jobs.project_dir(job.pid)
            self.assertTrue((folder / "qr.png").exists())
            with zipfile.ZipFile(folder / "study_sessions.zip") as zf:
                self.assertIn("site/qr.png", zf.namelist())

        run(go())


class ScriptLengthTests(unittest.TestCase):
    def test_script_prompt_targets_45_seconds(self):
        ai = FakeAI()
        run(research.make_script(ai, ProjectSpec("اللغة العربية", "م"), "عنوان", []))
        prompt = ai.prompts[-1]
        self.assertIn("45", prompt)
        self.assertIn("110", prompt)


if __name__ == "__main__":
    unittest.main()
