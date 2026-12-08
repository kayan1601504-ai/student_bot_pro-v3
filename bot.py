"""بوت تيليجرام: مشاريع تانية بكالوريا بالذكاء الاصطناعي (Gemini). واجهة الطالب ونقطة التشغيل."""
import asyncio
import functools
import json
import logging
import random
import sys
import time
from collections import OrderedDict
from pathlib import Path

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          PersistenceInput, PicklePersistence, filters)

import admin
import builders
import config
import htmldoc
import instance
import obs
import research
import texts as T
from admin import cmd_gen, cmd_grant  # noqa: F401
from ai import GeminiClient
from db import Database
from i18n import FOREIGN_SUBJECTS, LANG_BUTTONS, LANGS
from jobs import (FILES, REPDF_LABEL, RESEND_LABEL, Job, _delete_quiet, _send_file, cleanup_loop,  # noqa: F401
                  done_buttons,
                  drain, expected_kinds, job_from_row, missing_files, process_job, project_dir, rating_kb,
                  rebuild_with_names, saved_files, send_project_files, stopping, worker)
from models import ProjectSpec, result_from_json
from reminders import reminders_loop
from keypool import KeyPool
from packages import ORDER, PACKAGES, SUBJECTS
from ui import (AI, CANCEL_ROW, D, DANGER, MAIN_KB, PRIMARY, SUCCESS, ikb, main_kb, prices_kb, redact,  # noqa: F401
                reset_state, safe_edit, safe_name, split_text, url_btn)

log = logging.getLogger("bot")
HTML = ParseMode.HTML
IDEAS_PER_DAY = 12

# أقفال المستخدمين: عدد محدود، عشان كل مستخدم جديد ما يسيبهاش تكبر في الذاكرة للأبد
USER_LOCKS_MAX = 512
_user_locks: "OrderedDict[int, asyncio.Lock]" = OrderedDict()

CODE_FAIL_LIMIT = 5
CODE_FAIL_WINDOW = 600  # ثواني: بعدها محاولات الكود الغلط القديمة ما تتحسبش
IDEAS_WINDOW = 86400  # يوم


def _user_lock(uid: int) -> asyncio.Lock:
    """قفل المستخدم، مع تنضيف الأقدم استخداماً لو العدد زاد عن الحد."""
    lock = _user_locks.get(uid)
    if lock is None:
        lock = _user_locks[uid] = asyncio.Lock()
    _user_locks.move_to_end(uid)
    while len(_user_locks) > USER_LOCKS_MAX:
        oldest_uid, oldest = next(iter(_user_locks.items()))
        if oldest.locked():  # مقفول دلوقتي: ما نمسحوش من تحت إيد صاحبه
            break
        _user_locks.pop(oldest_uid)
    return lock


def _is_private(update) -> bool:
    chat = getattr(update, "effective_chat", None) or getattr(update, "effective_message", None)
    return str(getattr(chat, "type", "")).lower() == "private"


def guarded(fn):
    """رسائل المستخدم الواحد بتتنفذ بالترتيب (يمنع الضغط المزدوج)، والمحظور بيتوقف هنا."""

    @functools.wraps(fn)
    async def wrapper(update, ctx):
        uid = update.effective_user.id
        async with _user_lock(uid):
            if uid not in config.ADMIN_IDS and D(ctx).is_banned(uid):
                if update.callback_query:
                    await update.callback_query.answer()
                await update.effective_message.reply_text(T.BANNED)
                return
            await fn(update, ctx)

    return wrapper


SUBJECT_ICONS = {
    "البرمجة والذكاء الاصطناعي": "💻", "الثقافة المالية": "💰", "المحاسبة": "🧾", "إدارة الأعمال": "📈",
    "الفيزياء": "⚛️", "الرياضيات": "📐", "الكيمياء": "🧪", "علم النفس": "🧠", "اللغة العربية": "📖",
    "التاريخ": "🏛", "اللغة الأجنبية الأولى": "🌍", "اللغة الأجنبية الثانية": "🗣",
}


def subjects_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, s in enumerate(SUBJECTS):
        row.append((f"{SUBJECT_ICONS.get(s, '📚')} {s}", f"subj:{i}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(CANCEL_ROW)
    return ikb(*rows)


# ================================================================ أوامر عامة
@guarded
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    D(ctx).upsert_user(u.id, u.full_name, u.username)
    reset_state(ctx)
    await update.effective_message.reply_text(
        T.WELCOME.format(name=T.esc(u.first_name or ""), bot=T.esc(config.BOT_NAME)),
        reply_markup=main_kb(update), parse_mode=HTML,
    )
    if ctx.args:  # رابط تفعيل مباشر: t.me/<bot>?start=BK-XXXX-XXXX
        ctx.user_data["state"] = "code"
        await st_code(update, ctx, ctx.args[0])


@guarded
async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    reset_state(ctx)
    await menu_help(update, ctx)


@guarded
async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    reset_state(ctx)
    await update.effective_message.reply_text("تمام، لغيت 👌", reply_markup=main_kb(update))


# ================================================================ القايمة الرئيسية
async def menu_prices(update: Update, ctx) -> None:
    await update.effective_message.reply_text(T.packages_text(), reply_markup=prices_kb(), parse_mode=HTML)


async def menu_balance(update: Update, ctx) -> None:
    uid = update.effective_user.id
    db = D(ctx)
    await update.effective_message.reply_text(
        T.wallet_text(db.wallet(uid), db.trial_used(uid), db.list_projects(uid)), parse_mode=HTML
    )


async def menu_redeem(update: Update, ctx) -> None:
    ctx.user_data["state"] = "code"
    await update.effective_message.reply_text(T.ASK_CODE, parse_mode=HTML)


async def _start_new(update: Update, ctx, trial: bool) -> None:
    uid = update.effective_user.id
    db = D(ctx)
    msg = update.effective_message
    if db.active_project(uid):
        await msg.reply_text(T.BUSY)
        return
    if trial and db.trial_used(uid):
        await msg.reply_text(T.TRIAL_USED)
        return
    if not trial and not db.wallet(uid):
        await msg.reply_text(T.NO_CREDIT, reply_markup=prices_kb())
        return
    ctx.user_data["draft"] = {"trial": trial}
    await msg.reply_text(T.CHOOSE_SUBJECT, reply_markup=subjects_kb())


async def menu_new(update: Update, ctx) -> None:
    await _start_new(update, ctx, trial=False)


async def menu_trial(update: Update, ctx) -> None:
    await _start_new(update, ctx, trial=True)


async def menu_projects(update: Update, ctx) -> None:
    rows = D(ctx).list_projects(update.effective_user.id, 8)
    if not rows:
        await update.effective_message.reply_text(T.NO_PROJECTS, reply_markup=main_kb(update))
        return
    buttons = [[(f"{T.STATUS_ICON.get(r['status'], '•')} {safe_name(r['topic'] or '', 35)}", f"proj:{r['id']}")]
               for r in rows]
    await update.effective_message.reply_text(T.PROJECTS_HEAD, reply_markup=ikb(*buttons))


async def menu_help(update: Update, ctx) -> None:
    kb = None
    if config.SUPPORT_USERNAME:
        kb = InlineKeyboardMarkup([[url_btn("📞 كلّم الدعم", f"https://t.me/{config.SUPPORT_USERNAME}", SUCCESS)]])
    await update.effective_message.reply_text(
        T.HELP.format(days=config.KEEP_DAYS, uid=update.effective_user.id), reply_markup=kb, parse_mode=HTML
    )


MENU_ROUTES = {
    T.BTN_NEW: menu_new, T.BTN_REDEEM: menu_redeem, T.BTN_PRICES: menu_prices,
    T.BTN_BALANCE: menu_balance, T.BTN_TRIAL: menu_trial, T.BTN_PROJECTS: menu_projects, T.BTN_HELP: menu_help,
    T.BTN_ADMIN: admin.menu_admin,
}


# ================================================================ الرسائل النصية (حسب الحالة)
@guarded
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.effective_message.text or "").strip()
    route = MENU_ROUTES.get(text)
    if route:
        reset_state(ctx)
        await route(update, ctx)
        return
    handler = STATE_HANDLERS.get(ctx.user_data.get("state"))
    if handler:
        await handler(update, ctx, text)
    else:
        await update.effective_message.reply_text(T.USE_MENU, reply_markup=main_kb(update))


async def st_code(update: Update, ctx, text: str) -> None:
    uid = update.effective_user.id
    db = D(ctx)
    now = time.time()
    # المحاولات متخزنة في قاعدة البيانات: إعادة تشغيل البوت ما بتفتحش الباب للتخمين من الأول
    if db.throttle_count(uid, "code", now - CODE_FAIL_WINDOW) >= CODE_FAIL_LIMIT:
        await update.effective_message.reply_text(T.CODE_THROTTLE, reply_markup=main_kb(update))
        reset_state(ctx)
        return
    got = db.redeem_code(uid, text)
    if not got:
        db.throttle_hit(uid, "code", now)
        await update.effective_message.reply_text(T.CODE_BAD)
        return
    db.throttle_clear(uid, "code")
    package, qty = got
    p = PACKAGES[package]
    reset_state(ctx)
    await update.effective_message.reply_text(
        T.CODE_OK.format(qty=qty, emoji=p.emoji, name=p.name), reply_markup=main_kb(update)
    )


async def _after_topic(update: Update, ctx) -> None:
    draft = ctx.user_data["draft"]
    msg = update.effective_message
    if draft["trial"]:
        ctx.user_data.pop("state", None)
        await msg.reply_text(
            T.CONFIRM_TRIAL.format(subject=T.esc(draft["subject"]), topic=T.esc(draft["topic"])),
            reply_markup=ikb([("✅ ابدأ", "go")], CANCEL_ROW), parse_mode=HTML,
        )
    else:
        ctx.user_data["state"] = "names"
        await msg.reply_text(T.ASK_NAMES, reply_markup=ikb([("⏭ تخطي", "skipnames")], CANCEL_ROW))


async def st_topic(update: Update, ctx, text: str) -> None:
    if len(text) < 5:
        await update.effective_message.reply_text(T.TOPIC_SHORT)
        return
    if len(text) > 200:
        await update.effective_message.reply_text(T.TOPIC_LONG)
        return
    if "draft" not in ctx.user_data:
        await update.effective_message.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    ctx.user_data["draft"]["topic"] = text
    await _after_topic(update, ctx)


async def _choose_package(update: Update, ctx) -> None:
    uid = update.effective_user.id
    wallet = D(ctx).wallet(uid)
    msg = update.effective_message
    ctx.user_data.pop("state", None)
    if not wallet:
        reset_state(ctx)
        await msg.reply_text(T.NO_CREDIT, reply_markup=prices_kb())
        return
    rows = [[(f"{PACKAGES[k].emoji} {PACKAGES[k].name}  (عندك {wallet[k]})", f"pkg:{k}")] for k in ORDER if k in wallet]
    await msg.reply_text(T.CHOOSE_PACKAGE, reply_markup=ikb(*rows, CANCEL_ROW))


async def st_names(update: Update, ctx, text: str) -> None:
    if "draft" not in ctx.user_data:
        await update.effective_message.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    ctx.user_data["draft"]["names"] = text[:200]
    await _choose_package(update, ctx)


async def st_practice(update: Update, ctx, text: str) -> None:
    pr = ctx.user_data.get("practice")
    msg = update.effective_message
    if not pr:
        reset_state(ctx)
        await msg.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    if len(text) < 3:
        return
    q = pr["qs"][pr["i"]]
    await update.effective_chat.send_chat_action(ChatAction.TYPING)
    try:
        score, feedback = await research.evaluate_answer(AI(ctx), pr["topic"], q["q"], q["a"], text)
    except Exception as e:  # noqa: BLE001
        log.warning("evaluate failed: %s", redact(str(e)))
        await msg.reply_text("معرفتش أقيّم الإجابة دلوقتي 😕 جاوب تاني بعد شوية.")
        return
    pr["scores"].append(score)
    await msg.reply_text(T.PRACTICE_RESULT.format(score=score, feedback=feedback))
    pr["i"] += 1
    if pr["i"] < len(pr["qs"]):
        await msg.reply_text(
            T.PRACTICE_Q.format(i=pr["i"] + 1, n=len(pr["qs"]), q=pr["qs"][pr["i"]]["q"]),
            reply_markup=ikb([("⏹ إنهاء التدريب", "endpractice")]),
        )
    else:
        avg = round(sum(pr["scores"]) / len(pr["scores"]), 1)
        reset_state(ctx)
        await msg.reply_text(T.PRACTICE_END.format(avg=avg), reply_markup=main_kb(update))


async def _do_review(update: Update, ctx, draft_text: str) -> None:
    msg = update.effective_message
    pid = ctx.user_data.get("review_pid")
    proj = D(ctx).get_project(pid) if pid else None
    if not proj or proj["tg_id"] != update.effective_user.id:
        reset_state(ctx)
        await msg.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    if len(draft_text) < 200:
        await msg.reply_text(T.REVIEW_SHORT)
        return
    limit = PACKAGES[proj["package"]].review_limit
    if not D(ctx).bump_review(pid, limit):
        reset_state(ctx)
        await msg.reply_text(T.REVIEW_LIMIT, reply_markup=main_kb(update))
        return
    wait = await msg.reply_text(T.REVIEW_WAIT)
    try:
        out = await research.review_draft(AI(ctx), proj["topic"], proj["subject"], draft_text)
    except Exception as e:  # noqa: BLE001
        log.warning("review failed: %s", redact(str(e)))
        D(ctx).refund_review(pid)
        await wait.edit_text("حصلت مشكلة في المراجعة 😕 جرّب تاني (ماتحسبتش عليك).")
        return
    reset_state(ctx)
    await wait.delete()
    for part in split_text(out):
        await msg.reply_text(part)
    await msg.reply_text("لو عدّلت وعايز مراجعة تانية، اضغط زرار المراجعة تاني من رسالة المشروع.", reply_markup=main_kb(update))


async def st_review(update: Update, ctx, text: str) -> None:
    await _do_review(update, ctx, text)




@guarded
async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if ctx.user_data.get("state") != "review":
        await msg.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    doc = msg.document
    ext = Path(doc.file_name or "").suffix.lower()
    if ext not in (".docx", ".txt") or (doc.file_size or 0) > 2 * 1024 * 1024:
        await msg.reply_text(T.REVIEW_BAD_FILE)
        return
    tmp_dir = Path(config.OUTPUT_DIR) / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{update.effective_user.id}_{doc.file_unique_id}{ext}"
    try:
        tg_file = await doc.get_file()
        await tg_file.download_to_drive(tmp)
        text = await asyncio.to_thread(builders.read_text_from_file, tmp)
    except Exception as e:  # noqa: BLE001
        log.warning("could not read uploaded draft: %s", e)
        await msg.reply_text(T.REVIEW_BAD_FILE)
        return
    finally:
        tmp.unlink(missing_ok=True)
    await _do_review(update, ctx, text)


# ================================================================ الأزرار (Callbacks)
async def cb_cancel(update, ctx, data) -> None:
    reset_state(ctx)
    await safe_edit(update.callback_query, "تمام، لغيت 👌")
    await update.effective_message.reply_text(T.USE_MENU, reply_markup=main_kb(update))


async def cb_subject(update, ctx, data) -> None:
    q = update.callback_query
    draft = ctx.user_data.get("draft")
    if draft is None:
        await safe_edit(q, T.SESSION_OVER)
        return
    try:
        draft["subject"] = SUBJECTS[int(data.split(":")[1])]
    except (ValueError, IndexError):
        return
    draft.pop("lang", None)
    if draft["subject"] in FOREIGN_SUBJECTS:
        ctx.user_data.pop("state", None)
        buttons = [(label, f"lang:{code}") for code, label in LANG_BUTTONS.items()]
        await safe_edit(q, T.CHOOSE_LANG, ikb(buttons[:2], buttons[2:], CANCEL_ROW))
        return
    await _ask_topic(q, ctx, draft)


async def _ask_topic(q, ctx, draft) -> None:
    ctx.user_data["state"] = "topic"
    await safe_edit(q, f"المادة: {draft['subject']}\n\n{T.ASK_TOPIC}",
                    ikb([("💡 اقترحلي أفكار", "idea")], CANCEL_ROW))


async def cb_lang(update, ctx, data) -> None:
    draft = ctx.user_data.get("draft")
    code = data.split(":")[1]
    if not draft or "subject" not in draft or code not in LANGS:
        await safe_edit(update.callback_query, T.SESSION_OVER)
        return
    draft["lang"] = code
    await _ask_topic(update.callback_query, ctx, draft)


async def cb_idea(update, ctx, data) -> None:
    q = update.callback_query
    draft = ctx.user_data.get("draft")
    if not draft or "subject" not in draft:
        await safe_edit(q, T.SESSION_OVER)
        return
    n = ctx.user_data.get("ideas_n", 0)
    if n >= 3:
        await update.effective_message.reply_text(T.IDEAS_LIMIT)
        return
    # الحصة اليومية متخزنة في قاعدة البيانات، فإعادة التشغيل ما بترجّعهاش صفر
    db, uid, now = D(ctx), q.from_user.id, time.time()
    if db.throttle_count(uid, "idea", now - IDEAS_WINDOW) >= IDEAS_PER_DAY:
        await update.effective_message.reply_text(T.IDEAS_QUOTA)
        return
    db.throttle_hit(uid, "idea", now)
    ctx.user_data["ideas_n"] = n + 1
    await safe_edit(q, "⏳ بفكر في أفكار حلوة…")
    try:
        ideas = await research.suggest_ideas(AI(ctx), draft["subject"])
    except Exception as e:  # noqa: BLE001
        log.warning("ideas failed: %s", redact(str(e)))
        ideas = []
    if not ideas:
        await safe_edit(q, T.IDEAS_FAIL, ikb(CANCEL_ROW))
        return
    ctx.user_data["ideas"] = ideas
    body = "\n".join(f"{i}. {x}" for i, x in enumerate(ideas, 1))
    nums = [(str(i), f"ideapick:{i - 1}") for i in range(1, len(ideas) + 1)]
    await safe_edit(q, f"{T.IDEAS_HEAD.format(subject=draft['subject'])}\n\n{body}",
                    ikb(nums, [("🔄 أفكار تانية", "idea")], CANCEL_ROW))


async def cb_ideapick(update, ctx, data) -> None:
    draft, ideas = ctx.user_data.get("draft"), ctx.user_data.get("ideas")
    if not draft or not ideas:
        await safe_edit(update.callback_query, T.SESSION_OVER)
        return
    try:
        draft["topic"] = ideas[int(data.split(":")[1])]
    except (ValueError, IndexError):
        return
    await safe_edit(update.callback_query, f"الفكرة: {draft['topic']}")
    await _after_topic(update, ctx)


async def cb_skipnames(update, ctx, data) -> None:
    if "draft" not in ctx.user_data:
        await safe_edit(update.callback_query, T.SESSION_OVER)
        return
    ctx.user_data["draft"]["names"] = ""
    await safe_edit(update.callback_query, "تمام، من غير أسماء (تقدر تكتبها بإيدك في الغلاف).")
    await _choose_package(update, ctx)


def _confirm_view(draft: dict):
    """نص وأزرار شاشة التأكيد."""
    theme = builders.THEMES[draft.get("theme", "navy")]
    names = f"الأسماء: {T.esc(draft['names'])}\n" if draft.get("names") else ""
    p = PACKAGES[draft["package"]]
    text = T.CONFIRM.format(subject=T.esc(draft["subject"]), topic=T.esc(draft["topic"]), names=names,
                            package=f"{p.emoji} {p.name}") + T.CHOOSE_THEME.format(theme=theme.name)
    colors = {"navy": PRIMARY, "emerald": SUCCESS, "burgundy": DANGER}  # نفس لون الثيم تقريباً
    themes = [(("✔ " if key == draft.get("theme", "navy") else "") + t.name, f"theme:{key}", colors.get(key, PRIMARY))
              for key, t in builders.THEMES.items()]
    return text, ikb(themes, [("✅ ابدأ المشروع", "go")], CANCEL_ROW)


async def cb_package(update, ctx, data) -> None:
    q = update.callback_query
    draft = ctx.user_data.get("draft")
    key = data.split(":")[1]
    if not draft or "topic" not in draft or key not in PACKAGES:
        await safe_edit(q, T.SESSION_OVER)
        return
    if D(ctx).wallet(q.from_user.id).get(key, 0) < 1:
        await safe_edit(q, T.NO_CREDIT)
        return
    draft["package"] = key
    text, kb = _confirm_view(draft)
    await safe_edit(q, text, kb, HTML)


async def cb_theme(update, ctx, data) -> None:
    draft = ctx.user_data.get("draft")
    key = data.split(":")[1]
    if not draft or "package" not in draft or key not in builders.THEMES:
        await safe_edit(update.callback_query, T.SESSION_OVER)
        return
    draft["theme"] = key
    text, kb = _confirm_view(draft)
    await safe_edit(update.callback_query, text, kb, HTML)


async def cb_go(update, ctx, data) -> None:
    q = update.callback_query
    uid = q.from_user.id
    draft = ctx.user_data.get("draft")
    if not draft or "subject" not in draft or "topic" not in draft:
        await safe_edit(q, T.SESSION_OVER)
        return
    if stopping(ctx.application):  # بنقفل: مانقبلش مشروع جديد ومانخصمش رصيد
        await safe_edit(q, T.SHUTTING_DOWN)
        return
    db = D(ctx)
    if db.active_project(uid):
        await safe_edit(q, T.BUSY)
        return
    trial = bool(draft["trial"])
    package = "basic" if trial else draft.get("package")
    if package not in PACKAGES:
        await safe_edit(q, T.SESSION_OVER)
        return
    pid = db.start_project(uid, q.message.chat_id, package, draft["subject"], draft["topic"], draft.get("names", ""),
                           trial, draft.get("lang", "ar"), draft.get("theme", "navy"))
    if pid is None:
        await safe_edit(q, T.TRIAL_USED if trial else T.NO_CREDIT)
        return
    ctx.application.bot_data["queue"].put_nowait(job_from_row(db.get_project(pid)))
    reset_state(ctx)
    await safe_edit(q, T.QUEUED.format(pos=db.queue_position(pid)), ikb([("🚫 إلغاء الطلب", f"drop:{pid}")]))


async def cb_drop(update, ctx, data) -> None:
    proj = _owned_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    ok = D(ctx).cancel_queued(proj["id"], update.effective_user.id)
    if ok:
        await safe_edit(update.callback_query, T.CANCELLED_REFUND)
    else:
        await update.effective_message.reply_text(T.CANCEL_TOO_LATE)


async def cb_project(update, ctx, data) -> None:
    proj = _owned_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    pid, status = proj["id"], proj["status"]
    kind = "تجربة" if proj["is_trial"] else PACKAGES[proj["package"]].name
    rows = []
    if status == "done" and not proj["is_trial"]:
        if saved_files(pid):
            rows.append([(RESEND_LABEL, f"resend:{pid}")])
            rows += done_buttons(pid, proj["package"])
            if not proj["cover_edits"]:
                rows.append([("🖼 تعديل الغلاف (مجاني)", f"cover:{pid}")])
        rows.append([("⭐ قيّم المشروع", f"askrate:{pid}")])
    if status == "queued":
        rows.append([("🚫 إلغاء الطلب", f"drop:{pid}")])
    await update.effective_message.reply_text(
        T.project_card(proj, kind), reply_markup=ikb(*rows) if rows else None, parse_mode=HTML,
    )


async def cb_resend(update, ctx, data) -> None:
    proj = _owned_done_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    chat_id = update.callback_query.message.chat_id
    status = await send_project_files(ctx.application.bot, chat_id, proj["id"], proj["topic"], proj["package"])
    if not any(v != "missing" for v in status.values()):
        await update.effective_message.reply_text(T.FILES_GONE.format(days=config.KEEP_DAYS))
        return
    D(ctx).set_delivery(proj["id"], status)
    if "failed" in status.values():
        await update.effective_message.reply_text(T.SEND_FAILED)
        return
    # الملفات وصلت كلها: نرجّع أزرار المشروع (تدريب/مراجعة) بعدها
    buttons = done_buttons(proj["id"], proj["package"])
    await update.effective_message.reply_text(T.DONE, reply_markup=ikb(*buttons) if buttons else None)
    if missing_files(status):
        await update.effective_message.reply_text(T.PDF_MISSING, reply_markup=ikb([(REPDF_LABEL, f"repdf:{proj['id']}")]))


async def cb_repdf(update, ctx, data) -> None:
    """إعادة محاولة الـ PDF الناقص من الملف المحفوظ (HTML → PDF)، وبعت اللي اتعمل بس."""
    proj = _owned_done_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    pid, folder = proj["id"], project_dir(proj["id"])
    want = [k for k in expected_kinds(proj["package"]) if k in PDF_KINDS]
    chat_id = update.callback_query.message.chat_id
    delivery = D(ctx).delivery(pid)
    missing = [k for k in want if not (folder / FILES[k][0]).exists()]
    if missing:
        spec = ProjectSpec(proj["subject"], proj["topic"], proj["package"], proj["names"] or "",
                           proj["lang"] or "ar", proj["theme"] or "navy")
        try:
            result = result_from_json((folder / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            result = None
            log.warning("repdf: result.json is missing, cannot re-render")
        makers = {
            "pdf": lambda: htmldoc.research_html(result, spec, full_sources=PACKAGES[spec.package].sources_page),
            "capsule_pdf": lambda: htmldoc.capsule_html(result, spec),
            "script_pdf": lambda: htmldoc.script_html(result, spec),
            "poster_pdf": lambda: htmldoc.poster_html(result, spec),
            "cover_print": lambda: htmldoc.cover_html(result, spec, print_mode=True),
            "poster_print": lambda: htmldoc.poster_html(result, spec, print_mode=True),
        }
        if result is not None:
            for kind in missing:
                try:
                    await asyncio.to_thread(htmldoc.render_pdf, makers[kind](), folder / FILES[kind][0])
                except Exception:  # noqa: BLE001
                    log.warning("repdf: %s still failing", kind)
    for kind in want:
        path = folder / FILES[kind][0]
        if not path.exists():
            delivery[kind] = "missing"
            continue
        try:
            await _send_file(ctx.application.bot, chat_id, path,
                             f"{FILES[kind][1]} - {safe_name(proj['topic'])}.pdf")
            delivery[kind] = "sent"
        except (TelegramError, OSError) as e:
            log.warning("could not send %s: %s", kind, redact(str(e)))
            delivery[kind] = "failed"
    D(ctx).set_delivery(pid, delivery)
    if missing_files(delivery):
        await update.effective_message.reply_text(T.PDF_STILL_MISSING)


async def cb_cover(update, ctx, data) -> None:
    """تعديل الغلاف المجاني: بنسأل عن الأسماء، وبعدها بنعيد بناء الملفات من المحفوظ."""
    proj = _owned_done_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    if proj["cover_edits"] >= 1:
        await update.effective_message.reply_text(T.COVER_LIMIT)
        return
    reset_state(ctx)
    ctx.user_data["state"] = "cover"
    ctx.user_data["cover_pid"] = proj["id"]
    await update.effective_message.reply_text(T.COVER_ASK)


async def st_cover(update, ctx, text: str) -> None:
    msg = update.effective_message
    pid = ctx.user_data.get("cover_pid")
    proj = D(ctx).get_project(pid) if pid else None
    if not proj or proj["tg_id"] != update.effective_user.id:
        reset_state(ctx)
        await msg.reply_text(T.USE_MENU, reply_markup=main_kb(update))
        return
    names = text.strip()[:200]
    if len(names) < 3:
        await msg.reply_text(T.COVER_ASK)
        return
    if not D(ctx).use_cover_edit(pid):  # مرة واحدة بس، وبذرّية
        reset_state(ctx)
        await msg.reply_text(T.COVER_LIMIT, reply_markup=main_kb(update))
        return
    wait = await msg.reply_text(T.COVER_WAIT)
    spec = ProjectSpec(proj["subject"], proj["topic"], proj["package"], names, proj["lang"] or "ar",
                       proj["theme"] or "navy")
    try:
        ok = await rebuild_with_names(pid, spec, names)
    except Exception as e:  # noqa: BLE001
        log.warning("cover edit failed: %s", redact(str(e)))
        ok = False
    if not ok:
        D(ctx).refund_cover_edit(pid)  # ماتحسبتش على الطالب
        reset_state(ctx)
        await _delete_quiet(wait)
        await msg.reply_text(T.COVER_FAIL, reply_markup=main_kb(update))
        return
    D(ctx).set_names(pid, names)
    reset_state(ctx)
    await _delete_quiet(wait)
    await msg.reply_text(T.COVER_DONE)
    status = await send_project_files(ctx.application.bot, msg.chat_id, pid, proj["topic"], proj["package"])
    D(ctx).set_delivery(pid, status)
    if missing_files(status):
        await msg.reply_text(T.PDF_MISSING, reply_markup=ikb([(REPDF_LABEL, f"repdf:{pid}")]))


async def cb_remind(update, ctx, data) -> None:
    """زرار التذكير: نفس تدريب المناقشة من الأسئلة المحفوظة في التذكير."""
    proj = _owned_done_project(ctx, update.effective_user.id, data.split(":")[1])
    if not proj:
        return
    qa = json.loads((D(ctx).reminder_for(proj["id"]) or {})["payload"] or "[]") if D(ctx).reminder_for(proj["id"]) else []
    if not qa:
        await update.effective_message.reply_text(T.FILES_GONE.format(days=config.KEEP_DAYS))
        return
    qs = random.sample(qa, min(5, len(qa)))
    reset_state(ctx)
    ctx.user_data["state"] = "practice"
    ctx.user_data["practice"] = {"pid": proj["id"], "qs": qs, "i": 0, "scores": [], "topic": proj["topic"]}
    await update.effective_message.reply_text(T.PRACTICE_START.format(n=len(qs)))
    await update.effective_message.reply_text(
        T.PRACTICE_Q.format(i=1, n=len(qs), q=qs[0]["q"]), reply_markup=ikb([("⏹ إنهاء التدريب", "endpractice")]))


async def cb_askrate(update, ctx, data) -> None:
    proj = _owned_done_project(ctx, update.effective_user.id, data.split(":")[1])
    if proj:
        await update.effective_message.reply_text(T.RATE_ASK, reply_markup=rating_kb(proj["id"]))


async def cb_rate(update, ctx, data) -> None:
    try:
        _, pid_s, stars_s = data.split(":")
        pid, stars = int(pid_s), int(stars_s)
    except ValueError:
        return
    proj = _owned_project(ctx, update.effective_user.id, pid_s, status="done")
    if not proj or not 1 <= stars <= 5:
        return
    if D(ctx).rate(pid, update.effective_user.id, stars):
        await safe_edit(update.callback_query, T.RATE_THANKS.format(stars="⭐" * stars))


async def cb_redeem(update, ctx, data) -> None:
    ctx.user_data["state"] = "code"
    await update.effective_message.reply_text(T.ASK_CODE, parse_mode=HTML)


async def cb_help(update, ctx, data) -> None:
    q = update.callback_query
    step = data.split(":", 1)[1]
    if step == "start":
        await safe_edit(q, T.HELP1_Q1, ikb([("أيوه", "help:q1y"), ("لأ", "help:q1n")]))
    elif step == "q1y":
        await safe_edit(q, T.HELP1_Q2, ikb([("أيوه", "help:q2y"), ("لأ", "help:q2n")]))
    else:
        key = {"q1n": "basic", "q2n": "plus", "q2y": "pro_max"}.get(step)
        if not key:
            return
        p = PACKAGES[key]
        body = "\n".join(f"• {f}" for f in p.features)
        await safe_edit(q, f"أنسب باقة ليك: {p.emoji} <b>{p.name}</b> — {p.price} ج.م\n\n{body}",
                        prices_kb(), HTML)


def _owned_project(ctx, uid: int, pid_s: str, *, status: str | None = None, allow_trial: bool = True):
    """مشروع المستخدم نفسه بس — كل زرار بيفتح مشروع لازم يعدي من هنا الأول."""
    try:
        proj = D(ctx).get_project(int(pid_s))
    except (TypeError, ValueError):
        return None
    if not proj or proj["tg_id"] != uid:
        return None
    if status and proj["status"] != status:
        return None
    if not allow_trial and proj["is_trial"]:
        return None
    return proj


def _owned_done_project(ctx, uid: int, pid_s: str):
    return _owned_project(ctx, uid, pid_s, status="done", allow_trial=False)


async def cb_practice(update, ctx, data) -> None:
    uid = update.effective_user.id
    proj = _owned_done_project(ctx, uid, data.split(":")[1])
    if not proj or not PACKAGES[proj["package"]].practice:
        return
    qa_path = project_dir(proj["id"]) / "qa.json"
    try:
        qa = json.loads(qa_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        await update.effective_message.reply_text(T.FILES_GONE.format(days=config.KEEP_DAYS))
        return
    qs = random.sample(qa, min(5, len(qa)))
    reset_state(ctx)
    ctx.user_data["state"] = "practice"
    ctx.user_data["practice"] = {"pid": proj["id"], "qs": qs, "i": 0, "scores": [], "topic": proj["topic"]}
    await update.effective_message.reply_text(T.PRACTICE_START.format(n=len(qs)))
    await update.effective_message.reply_text(
        T.PRACTICE_Q.format(i=1, n=len(qs), q=qs[0]["q"]), reply_markup=ikb([("⏹ إنهاء التدريب", "endpractice")])
    )


async def cb_endpractice(update, ctx, data) -> None:
    reset_state(ctx)
    await update.effective_message.reply_text(T.PRACTICE_STOPPED, reply_markup=main_kb(update))


async def cb_review(update, ctx, data) -> None:
    uid = update.effective_user.id
    proj = _owned_done_project(ctx, uid, data.split(":")[1])
    if not proj or not PACKAGES[proj["package"]].review:
        return
    left = PACKAGES[proj["package"]].review_limit - proj["reviews_used"]
    if left <= 0:
        await update.effective_message.reply_text(T.REVIEW_LIMIT)
        return
    reset_state(ctx)
    ctx.user_data["state"] = "review"
    ctx.user_data["review_pid"] = proj["id"]
    await update.effective_message.reply_text(T.REVIEW_ASK.format(left=left))


PDF_KINDS = ("pdf", "capsule_pdf", "script_pdf", "poster_pdf", "cover_print", "poster_print")

STATE_HANDLERS = {"code": st_code, "topic": st_topic, "names": st_names, "practice": st_practice,
                  "review": st_review, "cover": st_cover, **admin.STATE_HANDLERS}

CALLBACKS = {
    "cancel": cb_cancel, "subj": cb_subject, "idea": cb_idea, "ideapick": cb_ideapick, "skipnames": cb_skipnames,
    "pkg": cb_package, "go": cb_go, "redeem": cb_redeem, "help": cb_help,
    "practice": cb_practice, "endpractice": cb_endpractice, "review": cb_review, "lang": cb_lang, "theme": cb_theme,
    "drop": cb_drop, "proj": cb_project, "resend": cb_resend, "repdf": cb_repdf, "cover": cb_cover,
    "remind": cb_remind, "askrate": cb_askrate, "rate": cb_rate,
    "bc": admin.cb_broadcast, "adm": admin.cb_panel,
}


@guarded
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not _is_private(update):
        # أزرار البوت في الجروبات: بنقفل الطلب من غير أي رد هناك، عشان بيانات المشروع
        # ما تظهرش لشات جروب
        await q.answer()
        return
    await q.answer()
    handler = CALLBACKS.get((q.data or "").split(":")[0])
    if handler:
        await handler(update, ctx, q.data or "")


# ================================================================ التشغيل
async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("unhandled error", exc_info=ctx.error)


async def post_init(app: Application) -> None:
    app.bot_data["queue"] = queue = asyncio.Queue()
    app.bot_data["stopping"] = asyncio.Event()  # بيتفعّل أول ما ييجي SIGTERM/SIGINT
    app.bot_data["busy"] = set()
    app.bot_data["username"] = app.bot.username
    app.bot_data["started_at"] = time.time()
    waiting, interrupted = app.bot_data["db"].recover()
    for r in waiting:  # اللي كان مستني يرجع لمكانه في الطابور
        queue.put_nowait(job_from_row(r))
    app.bot_data["workers"] = [asyncio.create_task(worker(app, i)) for i in range(config.WORKERS)]
    app.bot_data["workers"].append(asyncio.create_task(cleanup_loop()))
    app.bot_data["workers"].append(asyncio.create_task(reminders_loop(app)))
    for r in interrupted:
        try:
            await app.bot.send_message(r["chat_id"] or r["tg_id"], T.INTERRUPTED)
        except TelegramError:
            pass
    try:
        await app.bot.set_my_commands([
            BotCommand("start", "القايمة الرئيسية"),
            BotCommand("help", "المساعدة"),
            BotCommand("cancel", "إلغاء الخطوة الحالية"),
        ])
    except TelegramError as e:
        log.warning("set_my_commands failed: %s", e)
    log.info("bot ready — %d worker(s), %d Gemini key(s), %d job(s) resumed",
             config.WORKERS, len(app.bot_data["pool"]), len(waiting))
    if config.storage_is_persistent() is False:
        log.error("RAILWAY: no Volume is attached — bot.db, codes and credits will be LOST on every deploy")
        for admin_id in config.ADMIN_IDS:
            try:
                await app.bot.send_message(admin_id, T.NO_VOLUME_WARNING, parse_mode=HTML)
            except TelegramError:
                pass


async def post_stop(app: Application) -> None:
    """بيتنفذ بعد ما تيليجرام يبطّل يسلّمنا تحديثات جديدة وقبل ما الاتصال يتقفل (فالعمال لسه يقدروا يبعتوا)."""
    await drain(app)


async def post_shutdown(app: Application) -> None:
    for t in app.bot_data.get("workers", []):
        t.cancel()


def main() -> None:
    obs.install()
    logging.basicConfig(format=obs.LOG_FORMAT, level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # سطور httpx بتطبع توكن البوت جوه الرابط
    if not config.BOT_TOKEN:
        sys.exit("حط BOT_TOKEN في ملف .env")
    if not config.GEMINI_KEYS:
        log.warning("مفيش GEMINI_API_KEYS — البوت هيشتغل لكن مش هيعرف يعمل أبحاث")
    Path(config.OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
    for file_path in (config.DB_PATH, config.STATE_PATH):  # فولدر الـ Volume لازم يتأكد إنه موجود
        if file_path != ":memory:":
            Path(file_path).resolve().parent.mkdir(parents=True, exist_ok=True)
    lock = instance.InstanceLock(config.DB_PATH)
    try:
        lock.acquire(wait=config.LOCK_WAIT)
    except instance.AlreadyRunning as e:
        log.error("refusing to start: %s", e)
        sys.exit("فيه نسخة تانية من البوت شغالة على نفس قاعدة البيانات. وقّفها الأول.")

    pool = KeyPool(config.GEMINI_KEYS)
    ai = GeminiClient(pool, config.GEMINI_MODEL, timeout=config.AI_TIMEOUT, max_wait=config.AI_MAX_WAIT,
                      max_calls=config.AI_MAX_CALLS, thinking_budget=config.GEMINI_THINKING_BUDGET,
                      grounding=config.GEMINI_GROUNDING)
    # بنحفظ جلسات المستخدمين بس (bot_data فيه اتصالات مينفعش تتحفظ)
    persistence = PicklePersistence(
        filepath=config.STATE_PATH,
        store_data=PersistenceInput(bot_data=False, chat_data=False, user_data=True, callback_data=False),
    )
    app = (Application.builder().token(config.BOT_TOKEN).concurrent_updates(True).persistence(persistence)
           .post_init(post_init).post_stop(post_stop).post_shutdown(post_shutdown).build())
    app.bot_data.update(db=Database(config.DB_PATH), ai=ai, pool=pool)

    private = filters.ChatType.PRIVATE  # البوت للشات الخاص بس، عشان الأكواد ماتتكشفش في جروبات
    app.add_handler(CommandHandler("start", cmd_start, filters=private))
    app.add_handler(CommandHandler("help", cmd_help, filters=private))
    app.add_handler(CommandHandler("cancel", cmd_cancel, filters=private))
    for name, handler in admin.COMMANDS.items():
        app.add_handler(CommandHandler(name, handler, filters=private))
    # CallbackQueryHandler مابيقبلش filters، فالرفض بيحصل جوه on_callback نفسه (_is_private)
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.Document.ALL & private, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & private, on_text))
    app.add_error_handler(on_error)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
