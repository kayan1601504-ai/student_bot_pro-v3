"""الباقات والمواد. الأسعار هنا مؤقتة — غيّرها من .env (PRICE_BASIC / PRICE_PLUS / PRICE_PRO / PRICE_PRO_MAX)."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Package:
    key: str
    name: str
    emoji: str
    price: int
    words: int  # طول البحث التقريبي
    features: tuple[str, ...]
    files: frozenset[str]  # المخرجات: docx / pdf / capsule / pptx / script / poster / study / print
    practice: bool = False  # تدريب شفوي
    review_limit: int = 0  # عدد مراجعات المسودة
    reminder: bool = False  # تذكير شهري بعد التسليم
    sources_page: bool = False  # صفحة مصادر موثّقة بقائمة كاملة
    site: bool = False  # site.html + QR جوه ملف الجلسات
    badge: str = ""  # علامة بجانب الاسم في قائمة الأسعار

    @property
    def review(self) -> bool:
        return self.review_limit > 0


def _price(key: str, default: int) -> int:
    try:
        return int(os.getenv(f"PRICE_{key.upper()}", default))
    except ValueError:
        return default


_BASIC = frozenset({"docx", "pdf", "capsule", "capsule_pdf"})
_PLUS = _BASIC | {"pptx", "script", "script_pdf"}
_PRO = _PLUS | {"poster", "poster_pdf", "study"}

PACKAGES: dict[str, Package] = {
    "basic": Package(
        key="basic",
        name="باقة الورق (Basic)",
        emoji="🥉",
        price=_price("basic", 35),
        words=4000,
        features=(
            "بحث كامل (~4000 كلمة) بملفي Word وPDF",
            "تعديل واحد مجاني على الغلاف",
            "كبسولة مناقشة: أسئلة متوقعة من اللجنة وإجاباتها",
        ),
        files=_BASIC,
    ),
    "plus": Package(
        key="plus",
        name="Plus",
        emoji="🥈",
        price=_price("plus", 99),
        words=4000,
        features=(
            "كل ما في Basic",
            "عرض PowerPoint جاهز",
            "سكريبت للعرض (45 ثانية، حوالي 110-130 كلمة)",
        ),
        files=_PLUS,
    ),
    "pro": Package(
        key="pro",
        name="Pro",
        emoji="🥇",
        price=_price("pro", 140),
        words=4000,
        features=(
            "كل ما في Plus",
            "ملف مذاكرة من 6 جلسات (.zip)",
            "بوستر علمي A4",
            "تذكير شهري بعد التسليم",
        ),
        files=_PRO,
        practice=True,  # تدريب المناقشة كان في Pro قبل كده، ولسه شغال
        reminder=True,
        site=True,
        badge="الأكثر طلباً",
    ),
    "pro_max": Package(
        key="pro_max",
        name="Pro Max",
        emoji="💎",
        price=_price("pro_max", 180),
        words=4000,
        features=(
            "كل ما في Pro",
            "صفحة مصادر موثّقة بقائمة مراجع كاملة",
            "مراجعة مسودة إضافية (مرة واحدة)",
            "البوستر والغلاف بنسخة جاهزة للطباعة",
        ),
        files=_PRO | {"cover_print", "poster_print"},
        practice=True,
        review_limit=1,
        reminder=True,
        sources_page=True,
        site=True,
    ),
}

ORDER = ["basic", "plus", "pro", "pro_max"]

SUBJECTS = [
    "البرمجة والذكاء الاصطناعي",
    "الثقافة المالية",
    "المحاسبة",
    "إدارة الأعمال",
    "الفيزياء",
    "الرياضيات",
    "الكيمياء",
    "علم النفس",
    "اللغة العربية",
    "التاريخ",
    "اللغة الأجنبية الأولى",
    "اللغة الأجنبية الثانية",
]
