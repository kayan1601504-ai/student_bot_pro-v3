"""انتظار أسّي محدود مع جيتر — من غير أي اعتماد على تيليجرام، فبيشتغل في ai.py وretry.py."""
import random


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 30.0, rng=random.random) -> float:
    """base·2^attempt بحد أقصى cap، مضروب في 50-100% عشان العمال ما يعيدوش في نفس اللحظة."""
    return min(cap, base * (2 ** attempt)) * (0.5 + 0.5 * rng())
