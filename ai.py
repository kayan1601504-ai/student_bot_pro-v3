"""غلاف Gemini: تدوير المفاتيح + إعادة المحاولة + بحث جوجل (grounding)."""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from backoff import backoff_delay
from keypool import KeyPool
from models import Source

log = logging.getLogger(__name__)


class AIError(Exception):
    pass


class AIUnavailable(AIError):
    """كل المفاتيح مشغولة أو مفيش مفاتيح شغالة."""


@dataclass
class GenResult:
    text: str
    sources: list[Source] = field(default_factory=list)
    grounded: bool = False  # الرد اتولّد فعلاً ببحث جوجل؟


def classify_error(exc: Exception) -> str:
    """rate | auth | transient | fatal"""
    code = getattr(exc, "code", None)
    msg = str(exc).lower()
    if code == 429 or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg or re.search(r"\b429\b", msg):
        return "rate"
    if "api key not valid" in msg or "api_key_invalid" in msg or code in (401, 403) or "permission_denied" in msg:
        return "auth"
    if code in (500, 502, 503, 504) or any(
        w in msg for w in ("unavailable", "overloaded", "deadline", "timeout", "timed out", "internal", "connection", "temporarily")
    ):
        return "transient"
    return "fatal"


def parse_retry_after(exc: Exception) -> float | None:
    """بيطلّع مدة الانتظار اللي جوجل طلبتها لو موجودة، وبيعامل حد اليوم كراحة طويلة."""
    msg = str(exc)
    if re.search(r"per\s?day|PerDay", msg, re.I):
        return 3600.0
    m = re.search(r"retry(?:Delay|\s+in)\D{0,12}([0-9]+(?:\.[0-9]+)?)\s*s", msg, re.I)
    return float(m.group(1)) + 1.0 if m else None


def extract_sources(resp) -> list[Source]:
    out: list[Source] = []
    try:
        for cand in getattr(resp, "candidates", None) or []:
            gm = getattr(cand, "grounding_metadata", None)
            for ch in getattr(gm, "grounding_chunks", None) or []:
                web = getattr(ch, "web", None)
                if web and getattr(web, "uri", None):
                    out.append(Source(title=(getattr(web, "title", None) or web.uri), url=web.uri))
    except Exception:  # noqa: BLE001 — المصادر إضافية، مانوقفش الشغل عشانها
        log.debug("could not extract grounding sources", exc_info=True)
    return out


class GeminiClient:
    def __init__(self, pool: KeyPool, model: str, *, timeout: int = 120, max_wait: int = 300,
                 max_attempts: int = 4, max_calls: int = 12, thinking_budget: str = "", grounding: str = "auto"):
        self.pool = pool
        self.model = model
        self.timeout = timeout
        self.max_wait = max_wait
        self.max_attempts = max_attempts
        self.max_calls = max_calls  # سقف صلب لكل نداءات الموديل في الطلب الواحد
        self.thinking_budget = thinking_budget
        self.grounding = (grounding or "auto").strip().lower()  # auto | off
        self._clients: dict[str, object] = {}

    async def generate(self, prompt: str, *, system: str | None = None, json_mode: bool = False,
                       grounded: bool = False, temperature: float = 0.7,
                       max_tokens: int | None = None) -> GenResult:
        if json_mode and grounded:
            raise ValueError("JSON mode and Google Search grounding can't be combined")
        if len(self.pool) == 0:
            raise AIUnavailable("مفيش مفاتيح Gemini متضافة")

        if self.grounding == "off":
            grounded = False  # الأدمن قفل بحث جوجل: مفيش نداء هيتبعت بيه أصلاً
        deadline = time.monotonic() + self.max_wait
        retry_same: tuple[int, str] | None = None  # مفتاح بنعيد عليه فوراً من غير بحث جوجل
        calls = 0  # كل نداء للموديل بيتحسب، حتى لو رجع 429
        attempts = 0
        last: Exception | None = None
        while True:
            # الميعاد بيتشيك كل لفة، عشان 429 متكررة ماتلفّش بعد الوقت المسموح
            if time.monotonic() >= deadline:
                raise AIUnavailable("استنيت كتير على Gemini وماعرفتش أكمّل") from last
            got, retry_same = (retry_same or self.pool.acquire()), None
            if got is None:
                wait = self.pool.next_available_in()
                if wait is None:
                    raise AIUnavailable("كل المفاتيح مش شغالة") from last
                left = deadline - time.monotonic()
                if wait > left:
                    raise AIUnavailable("كل المفاتيح مشغولة دلوقتي") from last
                await asyncio.sleep(min(wait, 15.0, max(left, 0.0)) + 0.2)
                continue
            if calls >= self.max_calls:
                raise AIError(f"عدد محاولات Gemini زاد عن الحد المسموح ({self.max_calls})") from last
            calls += 1

            idx, key = got
            # بحث جوجل مرفوض للمفتاح ده قريب (الباقة المجانية مابتدعمهوش): نكتب من غيره بدل ما نفشل
            use_grounding = grounded and self.pool.grounding_ok(idx)
            try:
                res = await asyncio.wait_for(
                    self._call(key, prompt, system, json_mode, use_grounding, temperature, max_tokens),
                    timeout=self.timeout,
                )
                if not res.text.strip():
                    raise RuntimeError("empty response from model (unavailable)")
                self.pool.report_ok(idx)
                res.grounded = use_grounding
                return res
            except asyncio.TimeoutError as e:
                last, kind = e, "transient"
            except Exception as e:  # noqa: BLE001
                last, kind = e, classify_error(e)

            if kind == "rate" and use_grounding:
                # 429 على نداء فيه بحث جوجل: غالباً البحث نفسه مش متاح (أو حصته خلصت) والموديل نفسه سليم.
                # نوقف البحث للمفتاح ده فترة ونعيد على نفس المفتاح من غيره، من غير ما نضيّع المفتاح.
                self.pool.report_no_grounding(idx)
                retry_same = (idx, key)
                log.warning("key #%s: Google Search grounding refused (429), retrying without it", idx)
            elif kind == "rate":
                self.pool.report_rate_limited(idx, parse_retry_after(last))
                log.warning("key #%s rate-limited, rotating", idx)
            elif kind == "auth":
                self.pool.report_bad_key(idx)
                log.error("key #%s rejected (invalid/forbidden) — disabled", idx)
            elif kind == "transient":
                attempts += 1
                if attempts >= self.max_attempts:
                    raise AIError(f"فشل الاتصال بـ Gemini: {last}") from last
                await asyncio.sleep(backoff_delay(attempts - 1, base=2.0, cap=8.0))  # أسّي + جيتر
            else:
                raise AIError(f"خطأ من Gemini: {last}") from last

    async def _call(self, key, prompt, system, json_mode, grounded, temperature, max_tokens) -> GenResult:
        from google import genai  # استيراد متأخر عشان الاختبارات تشتغل من غير المكتبة
        from google.genai import types

        client = self._clients.get(key)
        if client is None:
            client = self._clients[key] = genai.Client(api_key=key)

        cfg: dict = {"temperature": temperature}
        if system:
            cfg["system_instruction"] = system
        if json_mode:
            cfg["response_mime_type"] = "application/json"
        if grounded:
            cfg["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        if max_tokens:
            cfg["max_output_tokens"] = max_tokens
        if self.thinking_budget.lstrip("-").isdigit():
            cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=int(self.thinking_budget))

        resp = await client.aio.models.generate_content(
            model=self.model, contents=prompt, config=types.GenerateContentConfig(**cfg)
        )
        try:
            text = resp.text or ""
        except Exception:  # noqa: BLE001 — ساعات الرد بيتحجب فبيرمي استثناء
            text = ""
        return GenResult(text=text, sources=extract_sources(resp))
