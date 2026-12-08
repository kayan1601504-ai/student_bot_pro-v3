"""كل نصوص الواجهة هنا — عدّل فيها براحتك."""
import html

import config
from packages import ORDER, PACKAGES

BTN_NEW = "📄 إنشاء مشروع جديد"
BTN_REDEEM = "🎟 تفعيل كود"
BTN_PRICES = "💎 الباقات والأسعار"
BTN_BALANCE = "💰 رصيدي"
BTN_TRIAL = "🎁 تجربة مجانية"
BTN_PROJECTS = "📂 مشاريعي"
BTN_HELP = "❓ المساعدة"
BTN_ADMIN = "🛠 لوحة الإدارة"

LINE = "━━━━━━━━━━━━━━"

WELCOME = (
    "✨ <b>أهلاً بيك يا {name}</b> ✨\n\n"
    "🎓 أنا <b>{bot}</b>\n"
    "بجهّزلك مشروع تانية بكالوريا من الألف للياء:\n\n"
    "📄 بحث كامل بمراجع موثّقة\n"
    "📊 عرض تقديمي + سكريبت للعرض\n"
    "🎤 تدريب على المناقشة\n\n"
    "━━━━━━━━━━━━━━\n"
    "👇 اختار من القايمة تحت"
)

USE_MENU = "👇 اختار من القايمة تحت"

NO_CREDIT = (
    "💳 مفيش عندك رصيد دلوقتي 😅\n\n"
    "اشتري كود تفعيل وفعّله من زرار «🎟 تفعيل كود»،\n"
    "أو جرّب النسخة المجانية الأول 🎁"
)

ASK_CODE = "🎟 ابعتلي كود التفعيل\n\n<i>شكله زي:</i> <code>BK-XXXX-XXXX</code>"
CODE_BAD = "الكود ده مش صح أو اتستخدم قبل كده ❌\nتأكد منه وابعته تاني، أو اضغط أي زرار من القايمة."
CODE_THROTTLE = "جرّبت كذا مرة غلط ⛔ استنى شوية وحاول تاني."
CODE_OK = "✅ تمام! اتضاف لرصيدك:\n{qty} × {emoji} {name}\n\nاضغط «📄 إنشاء مشروع جديد» وابدأ 🚀"

CHOOSE_SUBJECT = "📚 اختار مادة المشروع 👇"
ASK_TOPIC = (
    "اكتب فكرة المشروع (عنوان أو وصف في سطر أو اتنين) ✍️\n"
    "أو اضغط «اقترحلي أفكار» وأنا أقترح عليك."
)
TOPIC_SHORT = "الفكرة قصيرة أوي، اكتبلي تفصيلة أكتر شوية (5 حروف على الأقل)."
TOPIC_LONG = "الفكرة طويلة، اختصرها في 200 حرف تقريباً."
IDEAS_HEAD = "دي أفكار مقترحة في «{subject}» — اختار واحدة 👇"
IDEAS_FAIL = "معرفتش أجيب أفكار دلوقتي 😕 اكتب فكرتك بنفسك أو جرّب كمان شوية."
IDEAS_LIMIT = "وصلت للحد الأقصى من اقتراحات الأفكار في الجلسة دي، اكتب فكرتك بنفسك."
ASK_NAMES = "اكتب اسمك أو أسماء الفريق اللي هتتكتب على الغلاف ✍️\nأو اضغط «تخطي»."
CHOOSE_PACKAGE = "اختار الباقة اللي هتستخدمها من رصيدك 👇"
CONFIRM = (
    "📝 <b>ملخص طلبك</b>\n"
    "━━━━━━━━━━━━━━\n"
    "📚 المادة: {subject}\n"
    "💡 الفكرة: {topic}\n"
    "{names}"
    "💎 الباقة: {package}\n"
    "━━━━━━━━━━━━━━\n"
    "هيتخصم من رصيدك مشروع واحد. نبدأ؟"
)
CONFIRM_TRIAL = (
    "🎁 <b>تجربة مجانية</b>\n"
    "━━━━━━━━━━━━━━\n"
    "📚 المادة: {subject}\n"
    "💡 الفكرة: {topic}\n"
    "━━━━━━━━━━━━━━\n"
    "هتاخد هيكل البحث + نموذج من أول قسم. نبدأ؟"
)
BUSY = "عندك مشروع شغال دلوقتي ⏳ استنى لما يخلص وبعدها ابدأ واحد جديد."
QUEUED = "✅ استلمت طلبك!\n\n🔢 ترتيبك في الطابور: {pos}\n⏱ هبعتلك الملفات أول ما تخلص (غالباً من 3 لـ 8 دقايق)."
PROGRESS = "⏳ {label}…\n{bar} {pct}%"
FAILED = (
    "حصلت مشكلة وأنا بجهّز مشروعك 😔\n"
    "رصيدك رجع زي ما كان، جرّب تاني كمان شوية. لو المشكلة اتكررت كلّم الدعم."
)
DONE = (
    "🎉 خلص مشروعك!\n\n"
    "⚠️ راجع المعلومات والمراجع كويس قبل التسليم، وعدّل بأسلوبك — "
    "ده عشان تبقى فاهم شغلك وقادر تناقشه."
)
TRIAL_DONE = "ده نموذج من اللي هتاخده في الباقات 👆\nعايز المشروع كامل؟ اشتري كود وفعّله من القايمة."
TRIAL_USED = "انت استخدمت التجربة المجانية قبل كده 🎁 لو عجبتك، اشتري كود وكمّل."

PRACTICE_START = "🎤 هنتدرب على المناقشة: {n} أسئلة. جاوب بكلامك زي ما هتجاوب قدام اللجنة."
PRACTICE_Q = "سؤال {i}/{n}:\n\n{q}"
PRACTICE_RESULT = "📊 النتيجة: {score}/10\n\n{feedback}"
PRACTICE_END = "خلصنا التدريب 👏 متوسط درجاتك: {avg}/10"
PRACTICE_STOPPED = "وقّفنا التدريب. تقدر تبدأ تاني في أي وقت من «📂 مشاريعي»."

REVIEW_ASK = (
    "📝 ابعتلي مسودتك: نص مباشر، أو ملف Word (.docx) أو نصي (.txt).\n"
    "(متاح لك {left} مراجعات متبقية)"
)
REVIEW_SHORT = "المسودة قصيرة، ابعتلي نص أطول شوية (200 حرف على الأقل)."
REVIEW_LIMIT = "وصلت للحد الأقصى: 3 مراجعات للمشروع ده."
REVIEW_WAIT = "⏳ بقرا المسودة…"
REVIEW_BAD_FILE = "ابعت ملف .docx أو .txt بس (وحجمه أقل من 2 ميجا)."

HELP1_Q1 = "محتاج عرض تقديمي (PowerPoint) وسكريبت للمناقشة؟"
HELP1_Q2 = "ومحتاج كمان بوستر علمي + تدريب شفوي + مراجعة لمسودتك؟"

ADMIN_ONLY = "الأمر ده للإدارة بس."
NO_VOLUME_WARNING = (
    "⚠️ <b>تنبيه مهم</b>\n\n"
    "البوت شغال على Railway من غير <b>Volume</b>، يعني قاعدة البيانات (الأكواد والأرصدة والمشاريع) "
    "هتتمسح مع أي نشر جديد!\n\n"
    "الحل: من Railway افتح الخدمة ← Volumes ← أضف Volume وخلّي الـ Mount Path هو <code>/data</code>، "
    "وبعدها اعمل Redeploy."
)
SHUTTING_DOWN = "البوت بيتعمله تحديث دلوقتي 🔧 ارجع كمل بعد دقيقة (رصيدك محفوظ ومتخصمش)."
PDF_MISSING = (
    "⚠️ ملف الـ PDF ماتعملش عندنا المرة دي، فباكدجك ناقصه ملف PDF.\n"
    "الحل: افتح ملف الـ Word واحفظه PDF (ملف ← حفظ باسم ← PDF)، أو اضغط الزرار تحت ونجرّب نحوّله تاني."
)
COVER_ASK = (
    "🖼 تعديل الغلاف مجاني مرة واحدة لكل مشروع.\n"
    "ابعتلي الأسماء اللي تتكتب على الغلاف (زي: أحمد سعيد — مروان عبد الله)."
)
COVER_LIMIT = "تعديل الغلاف المجاني اتستخدم للمشروع ده. لو محتاج تعديل تاني كلّم الدعم."
COVER_WAIT = "⏳ بعدّل الغلاف وبرجّع الملفات…"
COVER_FAIL = "معرفتش أعدّل الغلاف دلوقتي 😕 جرّب تاني بعد شوية (التعديل ماتحسبش عليك)."
COVER_DONE = "الغلاف اتعدّل ✅ دي الملفات بالأسماء الجديدة:"
REMINDER = (
    "📚 فاكر مشروعك؟ عدّى شهر من التسليم.\n"
    "خد 5 دقايق راجع أهم النقط، ولو حابب ندرّبك على أسئلة المناقشة تاني اضغط الزرار."
)
REMINDER_BTN = "🎤 درّبني تاني"
SITE_NOTE = "🌐 ومعاهم ملف موقع جاهز يفتح على الموبايل (فيه ملخص البحث واختبار من أسئلة المناقشة)."
SITE_QR_NOTE = "📱 و QR بيوصّل للموقع على اللينك ده."
PDF_STILL_MISSING = (
    "لسه معرفتش أحوّل الـ PDF 😕 الـ Word كامل وسليم، احفظه PDF من «ملف ← حفظ باسم ← PDF»، "
    "ولو محتاج مساعدة كلّم الدعم."
)


CHOOSE_LANG = "هتكتب البحث بأنهي لغة؟ 🌍"
SESSION_OVER = "الجلسة انتهت، ابدأ من القايمة تاني 🙏"
BANNED = "حسابك موقوف ⛔ لو شايف إن ده غلط كلّم الدعم."
IDEAS_QUOTA = "طلبت أفكار كتير النهارده 😅 اكتب فكرتك بنفسك أو جرّب بعدين."
CHOOSE_THEME = "\n\n🎨 ألوان الملفات: {theme} (تقدر تغيّرها من تحت)"
NO_PROJECTS = "لسه معندكش مشاريع. ابدأ من «📄 إنشاء مشروع جديد» 👇"
PROJECTS_HEAD = "📂 مشاريعك — اختار واحد:"
FILES_GONE = "ملفات المشروع ده اتمسحت لأنه قديم (بنحتفظ بيها {days} يوم) 😕"
SEND_FAILED = "مشروعك جاهز بس حصلت مشكلة في الإرسال 😕 نزّله من «📂 مشاريعي» (رصيدك محسوب مرة واحدة)."
CANCELLED_REFUND = "لغيت الطلب ✅ ورصيدك رجع."
CANCEL_TOO_LATE = "الطلب بدأ يتنفذ أو اتقفل، مينفعش يتلغي دلوقتي."
INTERRUPTED = "البوت اتعمله إعادة تشغيل وطلبك اتقطع 😔 رصيدك رجع، ابدأ مشروعك تاني."
RATE_ASK = "إيه رأيك في المشروع؟ قيّمه ⭐"
RATE_THANKS = "شكراً على تقييمك {stars} 🙏"

HELP = (
    "❓ <b>إزاي أستخدم البوت؟</b>\n"
    "━━━━━━━━━━━━━━\n"
    "1️⃣ اشتري كود وفعّله من «🎟 تفعيل كود».\n"
    "2️⃣ «📄 إنشاء مشروع جديد» ← المادة ← الفكرة ← الأسماء ← الباقة.\n"
    "3️⃣ استنى الملفات (غالباً من 3 لـ 8 دقايق).\n"
    "4️⃣ من «📂 مشاريعي» تنزّل الملفات تاني، وتتدرب وتراجع (باقة Pro).\n\n"
    "💡 <b>أسئلة متكررة</b>\n"
    "• لو المشروع فشل: رصيدك بيرجع لوحده.\n"
    "• الملفات محفوظة {days} يوم.\n"
    "• /cancel لإلغاء أي خطوة.\n"
    "• رقم حسابك (للدعم): <code>{uid}</code>"
)


STATUS_ICON = {"done": "✅", "failed": "❌", "queued": "⏳", "running": "⚙️", "cancelled": "🚫"}
STATUS_NAME = {"done": "جاهز", "failed": "فشل (الرصيد رجع)", "queued": "في الطابور", "running": "بيتنفذ",
               "cancelled": "ملغي"}


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def bar(pct: int, width: int = 10) -> str:
    """شريط تقدّم: ▰▰▰▰▱▱▱▱▱▱"""
    pct = max(0, min(100, int(pct)))
    full = round(width * pct / 100)
    return "▰" * full + "▱" * (width - full)


def progress(label: str, pct: int) -> str:
    return PROGRESS.format(label=label, pct=pct, bar=bar(pct))


def project_card(proj, kind: str) -> str:
    """كارت المشروع في «مشاريعي»."""
    icon = STATUS_ICON.get(proj["status"], "•")
    return (
        f"📄 <b>{esc(proj['topic'] or '')}</b>\n{LINE}\n"
        f"📚 المادة: {esc(proj['subject'] or '')}\n"
        f"💎 الباقة: {esc(kind)}\n"
        f"{icon} الحالة: {STATUS_NAME.get(proj['status'], proj['status'])}"
    )


def packages_text() -> str:
    lines = ["💎 <b>باقات المشروع</b>  <i>(للمادة الواحدة)</i>", LINE, ""]
    for key in ORDER:
        p = PACKAGES[key]
        badge = f"  🔥 <i>{p.badge}</i>" if p.badge else ""
        lines.append(f"{p.emoji} <b>{p.name}</b> — {p.price} ج.م{badge}")
        lines += [f"   ▫️ {f}" for f in p.features]
        lines.append("")
    lines.append(LINE)
    if config.SUPPORT_USERNAME:
        lines.append(f"📞 للحصول على كود تواصل مع @{config.SUPPORT_USERNAME}")
    return "\n".join(lines).strip()


def wallet_text(wallet: dict[str, int], trial_used: bool, projects) -> str:
    lines = ["💰 <b>رصيدك</b>", LINE]
    if wallet:
        for key in ORDER:
            if key in wallet:
                p = PACKAGES[key]
                lines.append(f"{p.emoji} {p.name}: <b>{wallet[key]}</b> مشروع")
    else:
        lines.append("مفيش رصيد حالياً.")
    lines.append("")
    lines.append("🎁 التجربة المجانية: " + ("اتستخدمت" if trial_used else "متاحة ✅"))
    if projects:
        lines.append(f"\n📂 <b>آخر مشاريعك</b>\n{LINE}")
        status = STATUS_ICON
        for r in projects:
            tag = "تجربة" if r["is_trial"] else PACKAGES[r["package"]].name
            lines.append(f"{status.get(r['status'], '•')} {esc((r['topic'] or '')[:40])} ({tag})")
    return "\n".join(lines)
