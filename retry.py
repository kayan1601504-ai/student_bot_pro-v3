"""تصنيف الأخطاء (مؤقت / دائم) وإعادة المحاولة بانتظار متزايد مع عشوائية."""
import asyncio
import logging

from backoff import backoff_delay  # noqa: F401
from telegram.error import BadRequest, ChatMigrated, Forbidden, InvalidToken, NetworkError, RetryAfter, TelegramError, TimedOut

log = logging.getLogger("bot")

TRANSIENT, PERMANENT = "transient", "permanent"


def classify_telegram(exc: BaseException) -> str:
    """مؤقت = يستاهل نعيد (شبكة، 429، 5xx، مهلة). دائم = إعادة المحاولة مش هتفرق."""
    if isinstance(exc, RetryAfter):
        return TRANSIENT
    # الترتيب مهم: BadRequest نفسها فرع من NetworkError في المكتبة
    if isinstance(exc, (Forbidden, BadRequest, ChatMigrated, InvalidToken)):
        return PERMANENT  # البوت متحظر، الشات مش موجود، طلب غلط
    msg = str(exc).lower()
    if "too large" in msg or "too big" in msg:
        return PERMANENT  # 413: الملف أكبر من حد تيليجرام
    if isinstance(exc, (TimedOut, NetworkError)):
        return TRANSIENT  # شبكة أو 5xx (Bad Gateway وأمثالها)
    if isinstance(exc, (OSError, ValueError)):
        return PERMANENT  # ملف مش موجود/بايظ على القرص
    return PERMANENT if isinstance(exc, TelegramError) else TRANSIENT


async def call_with_retry(fn, *, attempts: int = 4, base: float = 1.0, cap: float = 30.0, what: str = "call",
                          sleep=asyncio.sleep):
    """بينفّذ `fn()` (دالة async). المؤقت بس بيتعاد، والدائم بيطلع فوراً. آخر محاولة بترمي الخطأ نفسه."""
    for attempt in range(attempts):
        try:
            return await fn()
        except Exception as e:  # noqa: BLE001
            if classify_telegram(e) == PERMANENT or attempt == attempts - 1:
                raise
            wait = e.retry_after if isinstance(e, RetryAfter) else backoff_delay(attempt, base, cap)
            wait = min(float(getattr(wait, "total_seconds", lambda: wait)()), cap)  # RetryAfter ممكن يبقى timedelta
            log.warning("%s failed (%s), retry %d/%d in %.1fs", what, type(e).__name__, attempt + 1, attempts - 1, wait)
            await sleep(wait)
