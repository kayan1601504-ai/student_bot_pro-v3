"""مجموعة مفاتيح Gemini: بتلف على المفاتيح، ولو مفتاح اتحظر مؤقتاً (429) بتديله راحة وتكمل بالباقي."""
import time
from dataclasses import dataclass


@dataclass
class _Slot:
    key: str
    available_at: float = 0.0
    fails: int = 0
    disabled: bool = False
    used: int = 0
    no_grounding_until: float = 0.0  # بحث جوجل مش متاح للمفتاح ده لحد الوقت ده


def mask(key: str) -> str:
    return f"{key[:6]}…{key[-4:]}" if len(key) > 12 else "…"


class KeyPool:
    def __init__(self, keys, base_cooldown: float = 65.0, max_cooldown: float = 3600.0, clock=time.monotonic):
        seen: set[str] = set()
        self._slots: list[_Slot] = []
        for k in keys:
            if k and k not in seen:
                seen.add(k)
                self._slots.append(_Slot(k))
        self._cursor = 0
        self._base = base_cooldown
        self._max = max_cooldown
        self._clock = clock

    def __len__(self) -> int:
        return len(self._slots)

    def acquire(self) -> tuple[int, str] | None:
        """المفتاح الجاهز التالي (round-robin) أو None لو كلهم في راحة."""
        n = len(self._slots)
        now = self._clock()
        for step in range(n):
            i = (self._cursor + step) % n
            s = self._slots[i]
            if not s.disabled and s.available_at <= now:
                self._cursor = (i + 1) % n
                s.used += 1
                return i, s.key
        return None

    def next_available_in(self) -> float | None:
        """كام ثانية لحد ما أقرب مفتاح يبقى جاهز. None لو مفيش مفاتيح شغالة أصلاً."""
        now = self._clock()
        waits = [max(0.0, s.available_at - now) for s in self._slots if not s.disabled]
        return min(waits) if waits else None

    def report_ok(self, i: int) -> None:
        self._slots[i].fails = 0

    def report_rate_limited(self, i: int, retry_after: float | None = None) -> None:
        s = self._slots[i]
        s.fails += 1
        cooldown = retry_after if retry_after else min(self._base * (2 ** (s.fails - 1)), self._max)
        s.available_at = self._clock() + min(cooldown, self._max)

    def grounding_ok(self, i: int) -> bool:
        return self._slots[i].no_grounding_until <= self._clock()

    def report_no_grounding(self, i: int, seconds: float = 1800.0) -> None:
        """بحث جوجل (grounding) مرفوض للمفتاح ده (غالباً الباقة المجانية): نكمل من غيره بدل ما نعطّل المفتاح كله."""
        self._slots[i].no_grounding_until = self._clock() + seconds

    def report_bad_key(self, i: int) -> None:
        self._slots[i].disabled = True

    def status(self) -> list[dict]:
        now = self._clock()
        return [
            {
                "key": mask(s.key),
                "state": "disabled" if s.disabled else ("cooling" if s.available_at > now else "ready"),
                "wait": round(max(0.0, s.available_at - now)),
                "used": s.used,
                "grounding": s.no_grounding_until <= now,
            }
            for s in self._slots
        ]
