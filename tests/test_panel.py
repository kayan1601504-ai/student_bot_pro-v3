"""اختبارات لوحة الإدارة بالأزرار، الأزرار الملونة، ومسارات التخزين على Railway."""
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path

import test_core as core  # بيركّب ستابات تيليجرام قبل أي استيراد
from test_core import Harness, bot, run

import instance
import jobs
import texts as T
import ui

ROOT = Path(__file__).resolve().parent.parent


def buttons(markup):
    """كل أزرار لوحة مفاتيح (Inline أو Reply) كقايمة مسطّحة."""
    return [b for row in markup.args[0] for b in row]


class Admin:
    """أدمن (أيدي 1) ومستخدم عادي (50) على نفس قاعدة البيانات."""

    def __init__(self):
        bot.config.ADMIN_IDS = {1}
        self.h = Harness(uid=1)
        self.db = self.h.bd["db"]
        self.user = Harness(uid=50, shared=self.h.bd)
        self.db.upsert_user(50, "أحمد م", "ahmed")


class PanelTests(unittest.TestCase):
    def test_panel_opens_for_admin_only(self):
        async def go():
            a = Admin()
            await a.h.say(T.BTN_ADMIN)
            self.assertIn("لوحة الإدارة", a.h.last_reply())
            await a.user.say(T.BTN_ADMIN)
            self.assertEqual(a.user.last_reply(), T.ADMIN_ONLY)
            q = await a.user.tap("adm:stats")  # مستخدم عادي بيحاول يفتح شاشة إدارية بالـ callback
            self.assertEqual(q.edits, [])
            await a.user.tap("adm:gq:plus:5:1")
            self.assertEqual(a.db.unused_codes(), [])

        run(go())

    def test_admin_gets_extra_menu_row(self):
        a = Admin()
        admin_rows = ui.main_kb(a.h.update()).args[0]
        user_rows = ui.main_kb(a.user.update()).args[0]
        self.assertEqual(len(admin_rows), len(user_rows) + 1)
        self.assertEqual(admin_rows[-1][0].args[0], T.BTN_ADMIN)

    def test_every_screen_renders(self):
        async def go():
            a = Admin()
            for action in ("home", "stats", "queue", "keys", "sys", "audit", "codes", "cmds"):
                q = await a.h.tap(f"adm:{action}")
                self.assertTrue(q.edits and q.edits[-1], action)
            self.assertIn("حالة النظام", (await a.h.tap("adm:sys")).edits[-1])
            await a.h.tap("adm:backup")
            self.assertTrue(a.h.bot.docs[-1].endswith(".db"))
            q = await a.h.tap("adm:close")
            self.assertTrue(a.h.msg.deleted)

        run(go())

    def test_generate_codes_flow(self):
        async def go():
            a = Admin()
            await a.h.tap("adm:gen")
            await a.h.tap("adm:gp:plus")
            await a.h.tap("adm:gc:plus:3")
            await a.h.tap("adm:gq:plus:3:2")
            codes = a.db.unused_codes()
            self.assertEqual(len(codes), 3)
            self.assertTrue(all(c["package"] == "plus" and c["qty"] == 2 for c in codes))
            self.assertIn(codes[0]["code"], "\n".join(t for k, t, _ in a.h.msg.log if k == "reply"))
            await a.h.tap("adm:gq:hack:3:2")  # باقة مش موجودة
            await a.h.tap("adm:gq:plus:500:1")  # عدد أكبر من الحد
            await a.h.tap("adm:gq:plus:x:1")
            self.assertEqual(len(a.db.unused_codes()), 3)
            self.assertIn("gen", [r["action"] for r in a.db.audit_rows()])

        run(go())

    def test_grant_flow_and_validation(self):
        async def go():
            a = Admin()
            await a.h.tap("adm:grant")
            self.assertEqual(a.h.ctx.user_data["state"], "adm_grant_id")
            await a.h.say("مش رقم")
            self.assertEqual(a.h.ctx.user_data["state"], "adm_grant_id")  # لسه مستني أيدي صح
            await a.h.say("50")
            self.assertEqual(a.h.ctx.user_data["adm"], {"uid": 50})
            await a.h.tap("adm:grp:pro")
            await a.h.tap("adm:grq:pro:2")
            self.assertEqual(a.db.wallet(50), {"pro": 2})
            self.assertTrue(any(chat == 50 for chat, _, _ in a.h.bot.sent))  # المستخدم اتبلّغ
            await a.h.tap("adm:grq:pro:2")  # الجلسة اتمسحت: مفيش منح تاني
            self.assertEqual(a.db.wallet(50), {"pro": 2})

        run(go())

    def test_user_card_and_ban_buttons(self):
        async def go():
            a = Admin()
            await a.h.tap("adm:user")
            await a.h.say("999")  # مستخدم مش موجود
            self.assertEqual(a.h.ctx.user_data["state"], "adm_user_id")
            await a.h.say("50")
            self.assertIn("ahmed", a.h.last_reply())
            self.assertNotIn("state", a.h.ctx.user_data)
            await a.h.tap("adm:bn:50")
            self.assertTrue(a.db.is_banned(50))
            q = await a.h.tap("adm:ub:50")
            self.assertFalse(a.db.is_banned(50))
            await a.h.tap("adm:bn:1")  # مينفعش تحظر أدمن
            self.assertFalse(a.db.is_banned(1))
            a.db.mark_trial_used(50)
            await a.h.tap("adm:rt:50")
            self.assertFalse(a.db.trial_used(50))

        run(go())

    def test_ban_unban_by_id_and_menu_button_cancels_state(self):
        async def go():
            a = Admin()
            await a.h.tap("adm:ban")
            await a.h.say("1")  # أدمن: مرفوض
            self.assertFalse(a.db.is_banned(1))
            await a.h.say("50")
            self.assertTrue(a.db.is_banned(50))
            await a.h.tap("adm:unban")
            await a.h.say("50")
            self.assertFalse(a.db.is_banned(50))
            await a.h.tap("adm:ban")
            await a.h.say(T.BTN_HELP)  # زرار من القايمة بيلغي الخطوة
            self.assertNotIn("state", a.h.ctx.user_data)
            self.assertFalse(a.db.is_banned(50))

        run(go())

    def test_broadcast_and_revoke_from_panel(self):
        async def go():
            a = Admin()
            await a.h.tap("adm:bcast")
            await a.h.say("مرحبا\nيا شباب")
            self.assertEqual(a.h.ctx.user_data["broadcast"], "مرحبا\nيا شباب")
            await a.h.tap("bc:yes")
            await a.h.bd["broadcast_task"]
            self.assertIn((50, "مرحبا\nيا شباب"), [(c, t) for c, t, _ in a.h.bot.sent])

            [code] = a.db.create_codes("basic", 1)
            await a.h.tap("adm:revoke")
            await a.h.say(code)
            self.assertIsNone(a.db.redeem_code(60, code))

        run(go())

    def test_admin_states_are_ignored_for_non_admin(self):
        async def go():
            a = Admin()
            a.user.ctx.user_data["state"] = "adm_ban_id"  # حتى لو الحالة اتزرعت بطريقة ما
            await a.user.say("1")
            self.assertFalse(a.db.is_banned(1))
            a.user.ctx.user_data["state"] = "adm_grant_id"
            await a.user.say("50")
            self.assertEqual(a.db.wallet(50), {})

        run(go())


class ColoredButtonTests(unittest.TestCase):
    def test_style_by_callback(self):
        self.assertEqual(ui.style_for("go"), "success")
        self.assertEqual(ui.style_for("pkg:pro"), "success")
        self.assertEqual(ui.style_for("cancel"), "danger")
        self.assertEqual(ui.style_for("drop:3"), "danger")
        self.assertEqual(ui.style_for("bc:yes"), "success")
        self.assertEqual(ui.style_for("bc:no"), "danger")
        self.assertEqual(ui.style_for("subj:4"), "primary")

    def test_ikb_keeps_callback_data_and_accepts_explicit_style(self):
        kb = ui.ikb([("نعم", "go"), ("لأ", "cancel"), ("مخصص", "x:1", ui.DANGER)])
        got = [(b.kwargs["callback_data"], b.kwargs["style"]) for b in buttons(kb)]
        self.assertEqual(got, [("go", "success"), ("cancel", "danger"), ("x:1", "danger")])

    def test_main_keyboard_is_colored_and_routes_still_match(self):
        for b in buttons(ui.MAIN_KB):
            self.assertIn(b.kwargs["style"], ("primary", "success", "danger"))
        texts = {b.args[0] for b in buttons(ui.MAIN_KB)}
        self.assertTrue(texts <= set(bot.MENU_ROUTES))  # كل زرار له مسار

    def test_other_keyboards_have_styles(self):
        for kb in (bot.subjects_kb(), ui.prices_kb(), jobs.rating_kb(7)):
            self.assertTrue(all(b.kwargs.get("style") for b in buttons(kb)))
        stars = [b.kwargs["style"] for b in buttons(jobs.rating_kb(7))]
        self.assertEqual((stars[0], stars[2], stars[4]), ("danger", "primary", "success"))

    def test_confirm_screen_marks_selected_theme_and_colors_buttons(self):
        draft = {"subject": "الفيزياء", "topic": "الطاقة", "package": "pro", "theme": "emerald"}
        _, kb = bot._confirm_view(draft)
        labels = {b.kwargs["callback_data"]: b.args[0] for b in buttons(kb)}
        self.assertTrue(labels["theme:emerald"].startswith("✔"))
        self.assertFalse(labels["theme:navy"].startswith("✔"))
        styles = {b.kwargs["callback_data"]: b.kwargs["style"] for b in buttons(kb)}
        self.assertEqual((styles["go"], styles["cancel"]), ("success", "danger"))


class TextTests(unittest.TestCase):
    def test_progress_bar(self):
        self.assertEqual(T.bar(0), "▱" * 10)
        self.assertEqual(T.bar(100), "▰" * 10)
        self.assertEqual(T.bar(50), "▰" * 5 + "▱" * 5)
        self.assertEqual(T.bar(250), "▰" * 10)  # بيتقصّ على 100
        self.assertIn("45%", T.progress("بكتب", 45))

    def test_project_card_escapes_html(self):
        proj = {"topic": "<b>x</b> & y", "subject": "الفيزياء", "status": "done"}
        card = T.project_card(proj, "Pro")
        self.assertIn("&lt;b&gt;x&lt;/b&gt; &amp; y", card)
        self.assertIn("جاهز", card)

    def test_package_list_shows_badge_and_prices(self):
        text = T.packages_text()
        self.assertIn("الأكثر طلباً", text)
        self.assertIn("Pro Max", text)


class StorageTests(unittest.TestCase):
    """مسارات التخزين بتتحسب وقت استيراد config، فبنجرّبها في عملية منفصلة."""

    def _cfg(self, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("RAILWAY_", "DB_PATH", "OUTPUT_DIR", "STATE_PATH", "DATA_DIR"))}
        clean.update(env)
        code = "import config; print(config.DB_PATH, config.OUTPUT_DIR, config.STATE_PATH, config.storage_is_persistent())"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=clean, capture_output=True, text=True, check=True)
        return out.stdout.split()

    def test_railway_volume_is_picked_up_automatically(self):
        db, out, state, persistent = self._cfg(RAILWAY_PROJECT_ID="p", RAILWAY_VOLUME_MOUNT_PATH="/vol")
        self.assertEqual((db, out, state, persistent), ("/vol/bot.db", "/vol/output", "/vol/state.pickle", "True"))

    def test_railway_without_volume_is_flagged(self):
        *_, persistent = self._cfg(RAILWAY_PROJECT_ID="p")
        self.assertEqual(persistent, "False")

    def test_docker_data_dir_and_local_default(self):
        self.assertEqual(self._cfg(DATA_DIR="/data")[0], "/data/bot.db")
        db, _, _, persistent = self._cfg()
        self.assertEqual((db, persistent), ("bot.db", "None"))

    def test_explicit_paths_win_over_volume(self):
        db, *_ = self._cfg(RAILWAY_PROJECT_ID="p", RAILWAY_VOLUME_MOUNT_PATH="/vol", DB_PATH="/custom/x.db")
        self.assertEqual(db, "/custom/x.db")


class LockWaitTests(unittest.TestCase):
    def test_new_instance_waits_for_old_one_then_takes_over(self):
        import tempfile

        path = os.path.join(tempfile.mkdtemp(), "bot.db")
        old, new = instance.InstanceLock(path), instance.InstanceLock(path)
        old.acquire()
        with self.assertRaises(instance.AlreadyRunning):
            instance.InstanceLock(path).acquire(wait=0)
        threading.Timer(0.4, old.release).start()  # النسخة القديمة بتقفل بعد شوية (SIGTERM وقت النشر)
        new.acquire(wait=5, poll=0.1)
        new.release()

    def test_wait_gives_up_after_deadline(self):
        import tempfile

        path = os.path.join(tempfile.mkdtemp(), "bot.db")
        held = instance.InstanceLock(path)
        held.acquire()
        with self.assertRaises(instance.AlreadyRunning):
            instance.InstanceLock(path).acquire(wait=0.3, poll=0.1)
        held.release()


if __name__ == "__main__":
    unittest.main()
