"""إعدادات البوت — كلها بتتقرا من ملف .env"""
import os

from dotenv import load_dotenv

load_dotenv()


def _ids(value: str) -> set[int]:
    return {int(x) for x in value.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


# ---- تيليجرام ----
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BOT_NAME = os.getenv("BOT_NAME", "بوت مشاريع البكالوريا")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "").strip().lstrip("@")  # حسابك لشراء الأكواد
ADMIN_IDS = _ids(os.getenv("ADMIN_IDS", ""))

# ---- Gemini ----
GEMINI_KEYS = [k.strip() for k in os.getenv("GEMINI_API_KEYS", "").split(",") if k.strip()]
# Gemini أوقف إتاحة gemini-2.5-flash للمستخدمين الجدد؛ نستخدم النموذج الحالي.
_configured_gemini_model = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_MODEL = (
    "gemini-3.5-flash-lite"
    if _configured_gemini_model in ("", "gemini-2.5-flash")
    else _configured_gemini_model
)
GEMINI_THINKING_BUDGET = os.getenv("GEMINI_THINKING_BUDGET", "").strip()  # فاضي = مايتبعتش
# auto = يجرّب بحث جوجل ولو مرفوض (الباقة المجانية) يكمل من غيره | off = من غير بحث جوجل خالص
GEMINI_GROUNDING = os.getenv("GEMINI_GROUNDING", "auto").strip().lower()
AI_TIMEOUT = _int("AI_TIMEOUT", 120)  # ثواني لكل طلب
AI_MAX_WAIT = _int("AI_MAX_WAIT", 300)  # أقصى انتظار لو كل المفاتيح مشغولة
AI_MAX_CALLS = _int("AI_MAX_CALLS", 12)  # أقصى عدد نداءات للموديل في الطلب الواحد (سقف صلب)

# ---- التخزين ----
# الأولوية: متغير صريح (DB_PATH / OUTPUT_DIR / STATE_PATH) ← فولدر Volume بتاع Railway ← DATA_DIR ← فولدر المشروع.
# على Railway: أضف Volume للخدمة وهو هيتلقط لوحده (RAILWAY_VOLUME_MOUNT_PATH) من غير ما تغيّر أي مسار.
VOLUME_PATH = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
DATA_DIR = VOLUME_PATH or os.getenv("DATA_DIR", "").strip()
ON_RAILWAY = any(os.getenv(k) for k in ("RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT"))


def _path(name: str, filename: str) -> str:
    explicit = os.getenv(name, "").strip()
    if explicit:
        return explicit
    return os.path.join(DATA_DIR, filename) if DATA_DIR else filename


def storage_is_persistent() -> bool | None:
    """True لو البيانات على Volume، False لو على Railway من غير Volume (هتضيع مع كل نشر)، None لو مش معروف."""
    if not ON_RAILWAY:
        return None
    return bool(VOLUME_PATH) and os.path.abspath(DB_PATH).startswith(os.path.abspath(VOLUME_PATH))


# ---- التشغيل ----
DB_PATH = _path("DB_PATH", "bot.db")
OUTPUT_DIR = _path("OUTPUT_DIR", "output")
STATE_PATH = _path("STATE_PATH", "state.pickle")  # جلسات المستخدمين
LOCK_WAIT = _int("LOCK_WAIT", 0)  # ثواني ننتظر فيها النسخة القديمة تقفل وقت النشر (بدل ما نقع على طول)
WORKERS = _int("WORKERS", 2)  # كام مشروع يتعمل في نفس الوقت
SECTION_CONCURRENCY = _int("SECTION_CONCURRENCY", 2)  # كام قسم يتكتب بالتوازي في المشروع الواحد
KEEP_DAYS = _int("KEEP_DAYS", 14)  # مدة الاحتفاظ بملفات المشاريع
REMINDER_DAYS = _int("REMINDER_DAYS", 30)  # بعد كام يوم من التسليم يوصل التذكير (Pro / Pro Max)
SITE_BASE_URL = os.getenv("SITE_BASE_URL", "").strip()  # فاضي = مفيش QR
SHUTDOWN_GRACE = _int("SHUTDOWN_GRACE", 90)  # ثواني نستنى فيها المشاريع الشغالة تخلص قبل ما نرجّعها للطابور

# ---- الملفات ----
SOFFICE_CMD = os.getenv("SOFFICE_CMD", "soffice")  # لتحويل Word إلى PDF
ACADEMIC_YEAR = os.getenv("ACADEMIC_YEAR", "2026 / 2027")
