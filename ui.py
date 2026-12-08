"""أدوات الواجهة المشتركة بين ملفات البوت."""
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from telegram.error import TelegramError

import config
import texts as T
from ai import GeminiClient
from db import Database

log = logging.getLogger("bot")

# ---- ألوان الأزرار (Bot API 9.4+، محتاجة python-telegram-bot 22.7 أو أحدث) ----
# 🟢 أخضر = تأكيد/إجراء رئيسي   🔵 أزرق = اختيار/تنقّل   🔴 أحمر = إلغاء/إيقاف
# النسخ القديمة من تيليجرام بتتجاهل اللون وتعرض الزرار عادي، فمفيش أي خطر.
PRIMARY, SUCCESS, DANGER = "primary", "success", "danger"

_STYLE_EXACT = {"bc:yes": SUCCESS, "bc:no": DANGER}
_STYLE_BY_PREFIX = {
    # أخضر
    "go": SUCCESS, "pkg": SUCCESS, "redeem": SUCCESS, "resend": SUCCESS, "repdf": SUCCESS, "ideapick": SUCCESS,
    # أحمر
    "cancel": DANGER, "drop": DANGER, "endpractice": DANGER,
}


def style_for(data: str) -> str:
    """لون الزرار من الـ callback_data بتاعه (الافتراضي أزرق)."""
    return _STYLE_EXACT.get(data) or _STYLE_BY_PREFIX.get(data.split(":", 1)[0], PRIMARY)


def rk(text: str, style: str | None = None) -> KeyboardButton:
    """زرار في الكيبورد السفلي (ReplyKeyboard) بلون اختياري."""
    return KeyboardButton(text, style=style)


_MAIN_ROWS = [
    [rk(T.BTN_NEW, SUCCESS)],
    [rk(T.BTN_PROJECTS, PRIMARY), rk(T.BTN_BALANCE, PRIMARY)],
    [rk(T.BTN_REDEEM, SUCCESS), rk(T.BTN_TRIAL, SUCCESS)],
    [rk(T.BTN_PRICES, PRIMARY), rk(T.BTN_HELP, PRIMARY)],
]
_PLACEHOLDER = "اختار من القايمة 👇"
MAIN_KB = ReplyKeyboardMarkup(_MAIN_ROWS, resize_keyboard=True, input_field_placeholder=_PLACEHOLDER)
ADMIN_MAIN_KB = ReplyKeyboardMarkup(_MAIN_ROWS + [[rk(T.BTN_ADMIN, DANGER)]], resize_keyboard=True,
                                    input_field_placeholder=_PLACEHOLDER)
CANCEL_ROW = [("❌ إلغاء", "cancel")]
STATE_KEYS = ("state", "draft", "ideas", "ideas_n", "practice", "review_pid", "adm")


def main_kb(update=None) -> ReplyKeyboardMarkup:
    """القايمة الرئيسية: الأدمن بيشوف زرار «لوحة الإدارة» زيادة."""
    user = getattr(update, "effective_user", None)
    if user is not None and user.id in config.ADMIN_IDS:
        return ADMIN_MAIN_KB
    return MAIN_KB


def D(ctx) -> Database:
    return ctx.application.bot_data["db"]


def AI(ctx) -> GeminiClient:
    return ctx.application.bot_data["ai"]


def reset_state(ctx) -> None:
    for k in STATE_KEYS:
        ctx.user_data.pop(k, None)


def btn(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data=data, style=style or style_for(data))


def url_btn(text: str, url: str, style: str = PRIMARY) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, url=url, style=style)


def ikb(*rows: list[tuple]) -> InlineKeyboardMarkup:
    """صفوف أزرار: كل زرار (نص, data) أو (نص, data, لون). من غير لون بيتحدد من نوع الزرار."""
    return InlineKeyboardMarkup([[btn(*item) for item in row] for row in rows])


async def safe_edit(query, text: str, kb=None, parse_mode=None) -> None:
    try:
        await query.edit_message_text(text, reply_markup=kb, parse_mode=parse_mode)
    except TelegramError as e:  # مثلاً "message is not modified"
        log.debug("edit failed: %s", e)


def prices_kb() -> InlineKeyboardMarkup:
    rows = [[btn("🎯 ساعدني أختار", "help:start", PRIMARY), btn("🎟 معايا كود تفعيل", "redeem", SUCCESS)]]
    if config.SUPPORT_USERNAME:
        rows.append([url_btn("📞 تواصل لشراء كود", f"https://t.me/{config.SUPPORT_USERNAME}", SUCCESS)])
    return InlineKeyboardMarkup(rows)


def split_text(text: str, limit: int = 3900) -> list[str]:
    parts, cur = [], ""
    for para in text.split("\n\n"):
        if len(cur) + len(para) + 2 > limit and cur:
            parts.append(cur)
            cur = ""
        while len(para) > limit:
            parts.append(para[:limit])
            para = para[limit:]
        cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts or [""]


def safe_name(s: str, limit: int = 30) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n]+', " ", s).strip()
    if len(s) > limit:
        cut = s[:limit]
        s = cut.rsplit(" ", 1)[0] if " " in cut[limit // 2:] else cut
    return s.strip() or "مشروع"


_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def redact(s: str) -> str:
    return _KEY_RE.sub("[key]", s)
