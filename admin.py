"""لوحة الإدارة (أزرار) + أوامر الإدارة. كل حاجة هنا بتتجاهل أي حد مش في ADMIN_IDS."""
import asyncio
import logging
import os
import platform
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from telegram.constants import ParseMode
from telegram.error import TelegramError

import config
import texts as T
from packages import ORDER, PACKAGES
from ui import DANGER, PRIMARY, SUCCESS, D, ikb, safe_edit

log = logging.getLogger("bot")
HTML = ParseMode.HTML

HELP = (
    "🛠 <b>لوحة الإدارة</b>\n\n"
    "/gen &lt;basic|plus|pro|pro_max&gt; &lt;عدد&gt; [مشاريع/كود] — توليد أكواد\n"
    "/codes — الأكواد اللي لسه ماتستخدمتش\n"
    "/revoke &lt;كود&gt; — إلغاء كود\n"
    "/grant &lt;id&gt; &lt;باقة&gt; &lt;عدد&gt; — إضافة رصيد\n"
    "/user &lt;id&gt; — بيانات مستخدم\n"
    "/ban &lt;id&gt; و /unban &lt;id&gt;\n"
    "/broadcast &lt;رسالة&gt; — رسالة لكل المستخدمين\n"
    "/stats — إحصائيات\n"
    "/keys — حالة مفاتيح Gemini\n"
    "/backup — نسخة من قاعدة البيانات"
)


def is_admin(update) -> bool:
    return update.effective_user.id in config.ADMIN_IDS


def admin_only(fn):
    async def wrapper(update, ctx):
        if is_admin(update):
            await fn(update, ctx)

    wrapper.__doc__ = fn.__doc__
    return wrapper


def _audit(update, ctx, action: str, target="", detail: str = "") -> None:
    """إجراء إداري بيتسجّل في جدول audit_log (دائم) مش في اللوج بس."""
    D(ctx).audit(update.effective_user.id, action, target, detail)
    log.info("admin %s %s %s %s", update.effective_user.id, action, target, detail)


async def _reply(update, text: str, **kw) -> None:
    await update.effective_message.reply_text(text, **kw)


def _target(ctx) -> int | None:
    try:
        return int(ctx.args[0])
    except (IndexError, ValueError):
        return None


@admin_only
async def cmd_admin(update, ctx) -> None:
    await _reply(update, home_text(ctx), reply_markup=home_kb(), parse_mode=HTML)


async def menu_admin(update, ctx) -> None:
    """زرار «🛠 لوحة الإدارة» في القايمة الرئيسية."""
    if not is_admin(update):
        await _reply(update, T.ADMIN_ONLY)
        return
    await cmd_admin(update, ctx)


@admin_only
async def cmd_gen(update, ctx) -> None:
    """/gen <basic|plus|pro|pro_max> <العدد> [عدد المشاريع في الكود]"""
    a = ctx.args
    try:
        package, count = a[0].lower(), int(a[1])
        qty = int(a[2]) if len(a) > 2 else 1
        if package not in PACKAGES or not 1 <= count <= 100 or not 1 <= qty <= 20:
            raise ValueError
    except (IndexError, ValueError):
        await _reply(update, "الاستخدام: /gen <basic|plus|pro|pro_max> <العدد 1-100> [مشاريع لكل كود 1-20]")
        return
    await _do_gen(update, ctx, package, count, qty)


async def _do_gen(update, ctx, package: str, count: int, qty: int) -> None:
    """بيولّد الأكواد ويبعتها (نص قابل للنسخ + روابط تفعيل مباشرة). بيستخدمه الأمر والزرار."""
    codes = D(ctx).create_codes(package, count, qty)
    _audit(update, ctx, "gen", package, f"count={count} qty={qty}")
    p = PACKAGES[package]
    bot_username = ctx.application.bot_data.get("username")
    await _reply(update, f"{p.emoji} {count} كود {p.name} (×{qty}):\n\n" + "\n".join(f"<code>{c}</code>" for c in codes),
                 parse_mode=HTML)
    if bot_username and count <= 20:
        links = "\n".join(f"https://t.me/{bot_username}?start={c}" for c in codes)
        await _reply(update, "🔗 روابط تفعيل مباشرة (الطالب يضغط الرابط والكود يتفعّل):\n\n" + links)


@admin_only
async def cmd_grant(update, ctx) -> None:
    try:
        uid, package, qty = int(ctx.args[0]), ctx.args[1].lower(), int(ctx.args[2])
        if package not in PACKAGES or not 1 <= qty <= 50:
            raise ValueError
    except (IndexError, ValueError):
        await _reply(update, "الاستخدام: /grant <tg_id> <basic|plus|pro|pro_max> <العدد>")
        return
    note = await _do_grant(update, ctx, uid, package, qty)
    await _reply(update, f"تمام ✅ {note}")


async def _do_grant(update, ctx, uid: int, package: str, qty: int) -> str:
    """بيضيف الرصيد ويبلّغ المستخدم. بيرجّع ملاحظة عن نجاح التبليغ."""
    D(ctx).add_credit(uid, package, qty)
    _audit(update, ctx, "grant", uid, f"{package} x{qty}")
    p = PACKAGES[package]
    try:
        await ctx.application.bot.send_message(uid, T.CODE_OK.format(qty=qty, emoji=p.emoji, name=p.name))
        return "والمستخدم اتبلّغ."
    except TelegramError:
        return "بس معرفتش أبلّغ المستخدم."


def stats_text(ctx) -> str:
    db = D(ctx)
    s = db.stats()
    sold = db.redeemed_by_package()
    revenue = sum(n * PACKAGES[k].price for k, n in sold.items() if k in PACKAGES)
    by_pkg = " | ".join(f"{PACKAGES[k].name}: {sold.get(k, 0)}" for k in ORDER)
    rating = f"{s['rating_avg']}/5 ({s['rating_count']} تقييم)" if s["rating_count"] else "لسه مفيش"
    return (
        f"👥 المستخدمين: {s['users']} (+{s['users_today']} النهارده)\n"
        f"🎟 الأكواد: {s['codes_redeemed']}/{s['codes_total']} مستخدمة\n"
        f"📦 المشاريع المفعّلة بأكواد: {by_pkg}\n"
        f"💵 قيمتها التقديرية بالأسعار الحالية: {revenue} ج.م\n"
        f"✅ خلصت: {s['projects_done']}  ❌ فشلت: {s['projects_failed']}\n"
        f"🗓 طلبات النهارده (UTC): {s['projects_today']}\n"
        f"⏳ شغالة/مستنية: {s['projects_active']} (الطابور: {_qsize(ctx)})\n"
        f"⭐ التقييم: {rating}"
    )


def _qsize(ctx) -> int:
    q = ctx.application.bot_data.get("queue")
    return q.qsize() if q is not None else 0


def keys_text(ctx) -> str:
    rows = ctx.application.bot_data["pool"].status()
    if not rows:
        return "مفيش مفاتيح Gemini متضافة."
    icon = {"ready": "🟢", "cooling": "🟡", "disabled": "🔴"}
    return "\n".join(
        f"{icon[r['state']]} {r['key']} — استخدام: {r['used']}" + (f" — راحة {r['wait']}ث" if r["wait"] else "")
        for r in rows)


@admin_only
async def cmd_stats(update, ctx) -> None:
    await _reply(update, stats_text(ctx))


@admin_only
async def cmd_keys(update, ctx) -> None:
    await _reply(update, keys_text(ctx))


@admin_only
async def cmd_user(update, ctx) -> None:
    uid = _target(ctx)
    user = D(ctx).get_user(uid) if uid is not None else None
    if not user:
        await _reply(update, "الاستخدام: /user <tg_id> (لمستخدم فتح البوت قبل كده)")
        return
    await _reply(update, user_card(ctx, uid, user))


def user_card(ctx, uid: int, user=None) -> str:
    db = D(ctx)
    user = user or db.get_user(uid)
    wallet = db.wallet(uid)
    lines = [
        f"👤 {user['name'] or '—'}  @{user['username'] or '—'}  ({uid})",
        "⛔ محظور" if user["banned"] else "🟢 نشط",
        "الرصيد: " + (", ".join(f"{k}×{v}" for k, v in wallet.items()) or "مفيش"),
        "آخر المشاريع:",
    ]
    lines += [f"#{r['id']} {T.STATUS_ICON.get(r['status'], '•')} {(r['topic'] or '')[:40]}" for r in db.list_projects(uid, 8)]
    return "\n".join(lines)


async def _set_ban(update, ctx, banned: bool) -> None:
    uid = _target(ctx)
    if uid is None or uid in config.ADMIN_IDS:
        await _reply(update, "الاستخدام: /ban <tg_id> أو /unban <tg_id> (مينفعش تحظر أدمن)")
        return
    _apply_ban(update, ctx, uid, banned)
    await _reply(update, "اتحظر ⛔" if banned else "اتفك الحظر ✅")


def _apply_ban(update, ctx, uid: int, banned: bool) -> None:
    D(ctx).set_banned(uid, banned)
    _audit(update, ctx, "ban" if banned else "unban", uid)


@admin_only
async def cmd_ban(update, ctx) -> None:
    await _set_ban(update, ctx, True)


@admin_only
async def cmd_unban(update, ctx) -> None:
    await _set_ban(update, ctx, False)


def codes_text(ctx) -> str:
    rows = D(ctx).unused_codes()
    if not rows:
        return "مفيش أكواد متاحة. اعمل أكواد من «🎟 توليد أكواد»."
    body = "\n".join(f"<code>{r['code']}</code> — {r['package']} ×{r['qty']}" for r in rows)
    return f"آخر {len(rows)} كود لسه ماتستخدمش:\n\n{body}"


@admin_only
async def cmd_codes(update, ctx) -> None:
    await _reply(update, codes_text(ctx), parse_mode=HTML)


@admin_only
async def cmd_revoke(update, ctx) -> None:
    ok = bool(ctx.args) and D(ctx).revoke_code(ctx.args[0])
    _audit(update, ctx, "revoke", ctx.args[0] if ctx.args else "", f"ok={ok}")
    await _reply(update, "الكود اتلغى ✅" if ok else "مش لاقي كود غير مستخدم بالرقم ده.")


@admin_only
async def cmd_backup(update, ctx) -> None:
    await _send_backup(update, ctx)


async def _send_backup(update, ctx) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"backup-{datetime.now():%Y%m%d-%H%M}.db"
        await asyncio.to_thread(D(ctx).backup_to, str(path))
        _audit(update, ctx, "backup")
        with open(path, "rb") as f:
            await ctx.application.bot.send_document(update.effective_user.id, f, filename=path.name)


@admin_only
async def cmd_broadcast(update, ctx) -> None:
    parts = (update.effective_message.text or "").split(maxsplit=1)  # بنحافظ على السطور
    if len(parts) < 2:
        await _reply(update, "الاستخدام: /broadcast <الرسالة>")
        return
    ctx.user_data["broadcast"] = parts[1]
    n = len(D(ctx).all_user_ids())
    await _reply(update, f"هتتبعت لـ {n} مستخدم:\n\n{parts[1]}",
                 reply_markup=ikb([("📣 ابعت", "bc:yes"), ("❌ إلغاء", "bc:no")]))


async def send_broadcast(bot, ids: list[int], text: str, report_to: int) -> None:
    ok = 0
    for uid in ids:
        try:
            await bot.send_message(uid, text)
            ok += 1
        except TelegramError as e:  # حاظر البوت مثلاً
            log.debug("broadcast to %s failed: %s", uid, e)
        await asyncio.sleep(0.05)  # تحت حدود تيليجرام
    await bot.send_message(report_to, f"📣 اتبعتت لـ {ok} من {len(ids)}.")


async def cb_broadcast(update, ctx, data) -> None:
    if not is_admin(update):
        return
    text = ctx.user_data.pop("broadcast", None)  # pop يمنع الإرسال مرتين
    if data != "bc:yes" or not text:
        await safe_edit(update.callback_query, "اتلغت 👌")
        return
    _audit(update, ctx, "broadcast", "", f"chars={len(text)} users={len(D(ctx).all_user_ids())}")
    await safe_edit(update.callback_query, "⏳ بيتم الإرسال… هبلّغك لما يخلص.")
    task = asyncio.create_task(send_broadcast(ctx.application.bot, D(ctx).all_user_ids(), text, update.effective_user.id))
    ctx.application.bot_data["broadcast_task"] = task


# ================================================================ لوحة الإدارة (أزرار)
# كل زرار callback_data بيبدأ بـ adm: والتنفيذ كله لأدمن بس. الخطوات اللي محتاجة كتابة (أيدي/نص) بتستخدم state.
BACK = [("🔙 لوحة الإدارة", "adm:home", PRIMARY)]
GEN_COUNTS = (1, 5, 10, 20, 50)
GEN_QTY = (1, 2, 3, 5)
GRANT_QTY = (1, 2, 3, 5, 10)


def home_text(ctx) -> str:
    s = D(ctx).stats()
    return (
        "🛠 <b>لوحة الإدارة</b>\n"
        f"{T.LINE}\n"
        f"👥 المستخدمين: <b>{s['users']}</b>  (+{s['users_today']} النهارده)\n"
        f"⏳ شغالة/مستنية: <b>{s['projects_active']}</b>  (الطابور: {_qsize(ctx)})\n"
        f"✅ خلصت: <b>{s['projects_done']}</b>   ❌ فشلت: <b>{s['projects_failed']}</b>\n"
        f"{T.LINE}\n"
        "اختار من الأزرار 👇"
    )


def home_kb():
    return ikb(
        [("📊 الإحصائيات", "adm:stats", PRIMARY), ("⏳ الطابور", "adm:queue", PRIMARY)],
        [("🎟 توليد أكواد", "adm:gen", SUCCESS), ("📋 الأكواد المتاحة", "adm:codes", PRIMARY)],
        [("💳 منح رصيد", "adm:grant", SUCCESS), ("👤 بيانات مستخدم", "adm:user", PRIMARY)],
        [("⛔ حظر", "adm:ban", DANGER), ("✅ فك حظر", "adm:unban", SUCCESS)],
        [("📣 إذاعة", "adm:bcast", PRIMARY), ("🔑 مفاتيح Gemini", "adm:keys", PRIMARY)],
        [("🩺 حالة النظام", "adm:sys", PRIMARY), ("🧾 سجل الإجراءات", "adm:audit", PRIMARY)],
        [("💾 نسخة احتياطية", "adm:backup", SUCCESS), ("🗑 إلغاء كود", "adm:revoke", DANGER)],
        [("📜 الأوامر", "adm:cmds", PRIMARY), ("✖️ إغلاق", "adm:close", DANGER)],
    )


def _fmt_duration(sec: float) -> str:
    sec = int(sec)
    d, rest = divmod(sec, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    return " ".join(x for x in (f"{d} يوم" if d else "", f"{h} س" if h else "", f"{m} د") if x)


def system_text(ctx) -> str:
    import htmldoc  # هنا عشان مانحمّلش WeasyPrint غير لما الأدمن يطلب الحالة

    bd = ctx.application.bot_data
    db_path = config.DB_PATH
    size = ""
    if db_path != ":memory:" and os.path.exists(db_path):
        size = f" ({os.path.getsize(db_path) / 1024:.0f} KB)"
    persistent = config.storage_is_persistent()
    storage = {
        True: "🟢 على Volume — البيانات بتفضل بعد أي نشر",
        False: "🔴 من غير Volume — البيانات هتضيع مع أي نشر جديد! أضف Volume للخدمة",
        None: "ℹ️ تشغيل محلي / Docker",
    }[persistent]
    tick = lambda ok: "✅" if ok else "❌"  # noqa: E731
    soffice = shutil.which(config.SOFFICE_CMD.split()[0]) is not None
    pool = bd.get("pool")
    return (
        "🩺 حالة النظام\n"
        f"{T.LINE}\n"
        f"🤖 البوت: @{bd.get('username') or '—'}\n"
        f"🐍 Python {platform.python_version()}   ⏱ شغال بقاله: {_fmt_duration(time.time() - bd.get('started_at', time.time()))}\n"
        f"💾 التخزين: {storage}\n"
        f"🗄 قاعدة البيانات: {db_path}{size}\n"
        f"📁 الملفات: {config.OUTPUT_DIR}\n"
        f"🔑 مفاتيح Gemini: {len(pool) if pool is not None else 0}   الموديل: {config.GEMINI_MODEL}\n"
        f"⚙️ العمال: {config.WORKERS}   الطابور: {_qsize(ctx)}\n"
        f"📄 تحويل PDF (WeasyPrint): {tick(htmldoc.renderer_available())}\n"
        f"📝 LibreOffice (Word → PDF): {tick(soffice)}\n"
        f"🌐 رابط الموقع (SITE_BASE_URL): {tick(bool(config.SITE_BASE_URL))}\n"
        f"👮 الأدمن: {len(config.ADMIN_IDS)}   ☎️ الدعم: {'@' + config.SUPPORT_USERNAME if config.SUPPORT_USERNAME else '—'}"
    )


def queue_text(ctx) -> str:
    rows = D(ctx).active_projects()
    if not rows:
        return "⏳ الطابور فاضي — مفيش مشاريع شغالة دلوقتي ✅"
    lines = [f"⏳ المشاريع الشغالة/المستنية ({len(rows)})", T.LINE]
    for r in rows:
        tag = "تجربة" if r["is_trial"] else PACKAGES[r["package"]].name
        lines.append(f"#{r['id']} {T.STATUS_ICON.get(r['status'], '•')} {(r['topic'] or '')[:30]} — {tag} — user {r['tg_id']}")
    return "\n".join(lines)


def audit_text(ctx) -> str:
    rows = D(ctx).audit_rows(15)
    if not rows:
        return "🧾 مفيش إجراءات مسجّلة لسه."
    lines = ["🧾 آخر الإجراءات الإدارية", T.LINE]
    for r in rows:
        lines.append(f"{(r['ts'] or '')[5:16].replace('T', ' ')} • {r['action']} {r['target'] or ''} {r['detail'] or ''}".strip())
    return "\n".join(lines)


def _parse_id(text: str) -> int | None:
    t = (text or "").strip()
    return int(t) if t.isdigit() else None


async def _edit(update, text: str, kb=None, html: bool = False) -> None:
    await safe_edit(update.callback_query, text, kb, HTML if html else None)


async def _ask(update, ctx, state: str, text: str) -> None:
    """بيطلب من الأدمن يكتب حاجة (أيدي/نص): الرسالة الجاية بتتعالج في st_*."""
    ctx.user_data["state"] = state
    await _edit(update, text, ikb([("❌ إلغاء", "adm:home", DANGER)]))


def _pkg_rows(prefix: str, extra: str = ""):
    return [[(f"{PACKAGES[k].emoji} {PACKAGES[k].name} — {PACKAGES[k].price} ج.م", f"{prefix}:{k}{extra}", SUCCESS)]
            for k in ORDER]


# ---------------- الشاشات البسيطة
async def p_home(update, ctx, args) -> None:
    ctx.user_data.pop("state", None)
    ctx.user_data.pop("adm", None)
    await _edit(update, home_text(ctx), home_kb(), html=True)


async def p_close(update, ctx, args) -> None:
    ctx.user_data.pop("state", None)
    ctx.user_data.pop("adm", None)
    try:
        await update.callback_query.message.delete()
    except TelegramError:
        await _edit(update, "اتقفلت 👌")


async def p_stats(update, ctx, args) -> None:
    await _edit(update, "📊 الإحصائيات\n" + T.LINE + "\n" + stats_text(ctx),
                ikb([("🔄 تحديث", "adm:stats", SUCCESS)], BACK))


async def p_queue(update, ctx, args) -> None:
    await _edit(update, queue_text(ctx), ikb([("🔄 تحديث", "adm:queue", SUCCESS)], BACK))


async def p_keys(update, ctx, args) -> None:
    await _edit(update, "🔑 مفاتيح Gemini\n" + T.LINE + "\n" + keys_text(ctx), ikb([("🔄 تحديث", "adm:keys", SUCCESS)], BACK))


async def p_sys(update, ctx, args) -> None:
    await _edit(update, system_text(ctx), ikb([("🔄 تحديث", "adm:sys", SUCCESS)], BACK))


async def p_audit(update, ctx, args) -> None:
    await _edit(update, audit_text(ctx), ikb(BACK))


async def p_codes(update, ctx, args) -> None:
    await _edit(update, codes_text(ctx), ikb([("🎟 توليد أكواد", "adm:gen", SUCCESS), ("🗑 إلغاء كود", "adm:revoke", DANGER)], BACK),
                html=True)


async def p_cmds(update, ctx, args) -> None:
    await _edit(update, HELP, ikb(BACK), html=True)


async def p_backup(update, ctx, args) -> None:
    await _send_backup(update, ctx)
    await _reply(update, "💾 النسخة الاحتياطية اتبعتت فوق 👆", reply_markup=ikb(BACK))


# ---------------- توليد الأكواد: باقة ← عدد ← مشاريع لكل كود
async def p_gen(update, ctx, args) -> None:
    await _edit(update, "🎟 <b>توليد أكواد</b>\nاختار الباقة 👇", ikb(*_pkg_rows("adm:gp"), BACK), html=True)


async def p_gp(update, ctx, args) -> None:
    if not args or args[0] not in PACKAGES:
        return
    pkg = args[0]
    p = PACKAGES[pkg]
    await _edit(update, f"{p.emoji} <b>{p.name}</b>\nكام كود تعمل؟", ikb(
        [(f"{n}", f"adm:gc:{pkg}:{n}", PRIMARY) for n in GEN_COUNTS], [("🔙 الباقات", "adm:gen", PRIMARY)]), html=True)


async def p_gc(update, ctx, args) -> None:
    try:
        pkg, count = args[0], int(args[1])
    except (IndexError, ValueError):
        return
    if pkg not in PACKAGES or not 1 <= count <= 100:
        return
    p = PACKAGES[pkg]
    await _edit(update, f"{p.emoji} <b>{p.name}</b> × {count} كود\nكل كود بيدّي كام مشروع؟", ikb(
        [(f"{q}", f"adm:gq:{pkg}:{count}:{q}", SUCCESS) for q in GEN_QTY], [("🔙 الباقات", "adm:gen", PRIMARY)]), html=True)


async def p_gq(update, ctx, args) -> None:
    try:
        pkg, count, qty = args[0], int(args[1]), int(args[2])
    except (IndexError, ValueError):
        return
    if pkg not in PACKAGES or not 1 <= count <= 100 or not 1 <= qty <= 20:
        return
    await _do_gen(update, ctx, pkg, count, qty)
    await _edit(update, f"✅ اتولّد {count} كود — الأكواد اتبعتت فوق 👆",
                ikb([("🎟 توليد تاني", "adm:gen", SUCCESS)], BACK))


# ---------------- منح رصيد: أيدي ← باقة ← عدد
async def p_grant(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_grant_id", "💳 منح رصيد\nابعتلي أيدي المستخدم (أرقام بس) 👇")


async def _grant_pick_package(update, ctx, uid: int, *, edit: bool) -> None:
    ctx.user_data["adm"] = {"uid": uid}
    ctx.user_data.pop("state", None)
    user = D(ctx).get_user(uid)
    who = f"{user['name']} ({uid})" if user else str(uid)
    text = f"💳 هتدّي {who} رصيد إيه؟ 👇"
    kb = ikb(*_pkg_rows("adm:grp"), BACK)
    if edit:
        await _edit(update, text, kb)
    else:
        await _reply(update, text, reply_markup=kb)


async def st_grant_id(update, ctx, text: str) -> None:
    if not is_admin(update):
        return
    uid = _parse_id(text)
    if uid is None:
        await _reply(update, "الأيدي لازم يكون أرقام بس. ابعته تاني 👇", reply_markup=ikb([("❌ إلغاء", "adm:home", DANGER)]))
        return
    await _grant_pick_package(update, ctx, uid, edit=False)


async def p_grantto(update, ctx, args) -> None:
    uid = int(args[0]) if args and args[0].isdigit() else None
    if uid is not None:
        await _grant_pick_package(update, ctx, uid, edit=True)


async def p_grp(update, ctx, args) -> None:
    if not args or args[0] not in PACKAGES or "uid" not in ctx.user_data.get("adm", {}):
        await _edit(update, T.SESSION_OVER, ikb(BACK))
        return
    pkg = args[0]
    p = PACKAGES[pkg]
    await _edit(update, f"{p.emoji} {p.name}\nكام مشروع تضيف؟", ikb(
        [(f"{q}", f"adm:grq:{pkg}:{q}", SUCCESS) for q in GRANT_QTY], [("🔙 الباقات", "adm:grantto:" + str(ctx.user_data["adm"]["uid"]), PRIMARY)]))


async def p_grq(update, ctx, args) -> None:
    uid = ctx.user_data.get("adm", {}).get("uid")
    try:
        pkg, qty = args[0], int(args[1])
    except (IndexError, ValueError):
        return
    if uid is None or pkg not in PACKAGES or not 1 <= qty <= 50:
        await _edit(update, T.SESSION_OVER, ikb(BACK))
        return
    note = await _do_grant(update, ctx, uid, pkg, qty)
    ctx.user_data.pop("adm", None)
    p = PACKAGES[pkg]
    await _edit(update, f"✅ اتضاف {qty} × {p.emoji} {p.name} للمستخدم {uid} {note}", ikb([("💳 منح تاني", "adm:grant", SUCCESS)], BACK))


# ---------------- بيانات مستخدم (وأزرار سريعة: حظر / رصيد / تجربة)
def _user_kb(ctx, uid: int):
    user = D(ctx).get_user(uid)
    ban_btn = ("✅ فك الحظر", f"adm:ub:{uid}", SUCCESS) if user and user["banned"] else ("⛔ حظر", f"adm:bn:{uid}", DANGER)
    return ikb([ban_btn, ("💳 منح رصيد", f"adm:grantto:{uid}", SUCCESS)],
               [("🎁 رجّع التجربة المجانية", f"adm:rt:{uid}", PRIMARY)], BACK)


async def p_user(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_user_id", "👤 ابعتلي أيدي المستخدم (أرقام بس) 👇")


async def st_user_id(update, ctx, text: str) -> None:
    if not is_admin(update):
        return
    uid = _parse_id(text)
    user = D(ctx).get_user(uid) if uid is not None else None
    if not user:
        await _reply(update, "مش لاقي مستخدم بالأيدي ده (لازم يكون فتح البوت قبل كده). جرّب تاني 👇",
                     reply_markup=ikb([("❌ إلغاء", "adm:home", DANGER)]))
        return
    ctx.user_data.pop("state", None)
    await _reply(update, user_card(ctx, uid, user), reply_markup=_user_kb(ctx, uid))


async def _user_action(update, ctx, args, fn) -> None:
    uid = int(args[0]) if args and args[0].isdigit() else None
    if uid is None or not D(ctx).get_user(uid):
        return
    fn(uid)
    await _edit(update, user_card(ctx, uid), _user_kb(ctx, uid))


async def p_bn(update, ctx, args) -> None:
    if args and args[0].isdigit() and int(args[0]) in config.ADMIN_IDS:
        return  # مينفعش تحظر أدمن
    await _user_action(update, ctx, args, lambda uid: _apply_ban(update, ctx, uid, True))


async def p_ub(update, ctx, args) -> None:
    await _user_action(update, ctx, args, lambda uid: _apply_ban(update, ctx, uid, False))


async def p_rt(update, ctx, args) -> None:
    def reset(uid: int) -> None:
        D(ctx).reset_trial(uid)
        _audit(update, ctx, "reset_trial", uid)

    await _user_action(update, ctx, args, reset)


# ---------------- حظر / فك حظر بالأيدي
async def p_ban(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_ban_id", "⛔ ابعتلي أيدي المستخدم اللي هتحظره 👇")


async def p_unban(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_unban_id", "✅ ابعتلي أيدي المستخدم اللي هتفك حظره 👇")


async def _st_ban(update, ctx, text: str, banned: bool) -> None:
    if not is_admin(update):
        return
    uid = _parse_id(text)
    if uid is None or (banned and uid in config.ADMIN_IDS):
        await _reply(update, "أيدي غلط (أرقام بس، ومينفعش تحظر أدمن). ابعته تاني 👇",
                     reply_markup=ikb([("❌ إلغاء", "adm:home", DANGER)]))
        return
    _apply_ban(update, ctx, uid, banned)
    ctx.user_data.pop("state", None)
    await _reply(update, ("اتحظر ⛔ " if banned else "اتفك الحظر ✅ ") + str(uid), reply_markup=ikb(BACK))


async def st_ban_id(update, ctx, text: str) -> None:
    await _st_ban(update, ctx, text, True)


async def st_unban_id(update, ctx, text: str) -> None:
    await _st_ban(update, ctx, text, False)


# ---------------- إذاعة ( المعاينة والتأكيد بيعدّوا على نفس bc:yes / bc:no )
async def p_bcast(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_bcast", "📣 ابعتلي نص الرسالة اللي هتتبعت لكل المستخدمين 👇")


async def st_bcast(update, ctx, text: str) -> None:
    if not is_admin(update):
        return
    ctx.user_data.pop("state", None)
    ctx.user_data["broadcast"] = text
    n = len(D(ctx).all_user_ids())
    await _reply(update, f"هتتبعت لـ {n} مستخدم:\n\n{text}",
                 reply_markup=ikb([("📣 ابعت", "bc:yes"), ("❌ إلغاء", "bc:no")]))


# ---------------- إلغاء كود
async def p_revoke(update, ctx, args) -> None:
    await _ask(update, ctx, "adm_revoke", "🗑 ابعتلي الكود اللي عايز تلغيه (لسه ماتستخدمش) 👇")


async def st_revoke(update, ctx, text: str) -> None:
    if not is_admin(update):
        return
    ok = D(ctx).revoke_code(text)
    _audit(update, ctx, "revoke", text, f"ok={ok}")
    ctx.user_data.pop("state", None)
    await _reply(update, "الكود اتلغى ✅" if ok else "مش لاقي كود غير مستخدم بالرقم ده.", reply_markup=ikb(BACK))


_PANEL = {
    "home": p_home, "close": p_close, "stats": p_stats, "queue": p_queue, "keys": p_keys, "sys": p_sys,
    "audit": p_audit, "codes": p_codes, "cmds": p_cmds, "backup": p_backup,
    "gen": p_gen, "gp": p_gp, "gc": p_gc, "gq": p_gq,
    "grant": p_grant, "grantto": p_grantto, "grp": p_grp, "grq": p_grq,
    "user": p_user, "bn": p_bn, "ub": p_ub, "rt": p_rt,
    "ban": p_ban, "unban": p_unban, "bcast": p_bcast, "revoke": p_revoke,
}

STATE_HANDLERS = {
    "adm_grant_id": st_grant_id, "adm_user_id": st_user_id, "adm_ban_id": st_ban_id,
    "adm_unban_id": st_unban_id, "adm_bcast": st_bcast, "adm_revoke": st_revoke,
}


async def cb_panel(update, ctx, data) -> None:
    """كل أزرار adm:* — بتتجاهل أي حد مش أدمن."""
    if not is_admin(update):
        return
    _, _, rest = data.partition(":")
    action, *args = (rest or "home").split(":")
    handler = _PANEL.get(action)
    if handler:
        await handler(update, ctx, args)


COMMANDS = {
    "admin": cmd_admin, "gen": cmd_gen, "grant": cmd_grant, "stats": cmd_stats, "keys": cmd_keys, "user": cmd_user,
    "ban": cmd_ban, "unban": cmd_unban, "codes": cmd_codes, "revoke": cmd_revoke, "backup": cmd_backup,
    "broadcast": cmd_broadcast,
}
