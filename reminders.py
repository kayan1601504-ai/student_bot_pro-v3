"""التذكير الشهري (Pro / Pro Max): رسالة بعد شهر من التسليم بتفكّر الطالب ويقدر يبدأ تدريب سريع.

الموعد محفوظ في قاعدة البيانات (جدول reminders)، فإعادة تشغيل البوت ما بتضيّعوش.
"""
import asyncio
import json
import logging
from datetime import datetime, timezone

from telegram.error import Forbidden, TelegramError

import retry
import texts as T
from db import Database
from ui import ikb

log = logging.getLogger("bot")

CHECK_EVERY = 30 * 60  # كل نص ساعة: التذكير مش مستعجل للثانية


def _qa(payload: str) -> list[dict]:
    try:
        data = json.loads(payload or "[]")
        return [x for x in data if isinstance(x, dict) and x.get("q") and x.get("a")]
    except ValueError:
        return []


async def send_reminder(bot, db: Database, row) -> str:
    """بيبعت تذكير واحد. بيرجع: sent / blocked / failed."""
    kb = ikb([(T.REMINDER_BTN, f"remind:{row['project_id']}")]) if _qa(row["payload"]) else None

    async def once():
        await bot.send_message(row["chat_id"] or row["tg_id"], T.REMINDER, reply_markup=kb)

    try:
        await retry.call_with_retry(once, attempts=3, what="reminder")
    except Forbidden:
        log.info("reminder %s: user blocked the bot", row["id"])
        db.mark_reminder(row["id"], "blocked")
        return "blocked"
    except (TelegramError, OSError) as e:
        log.warning("reminder %s failed (%s)", row["id"], retry.classify_telegram(e))
        db.bump_reminder_attempt(row["id"])
        return "failed"
    db.mark_reminder(row["id"], "sent")
    return "sent"


async def reminders_loop(app, every: float = CHECK_EVERY) -> None:
    """بيلف على المستحق كل نص ساعة. أول لفة بعد دقيقة، عشان البوت يخلص التحميل."""
    db: Database = app.bot_data["db"]
    await asyncio.sleep(60)
    while True:
        try:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for row in db.due_reminders(now):
                await send_reminder(app.bot, db, row)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("reminders loop failed")
        await asyncio.sleep(every)
