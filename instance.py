"""منع نسختين من البوت يشتغلوا على نفس قاعدة البيانات (كانوا هيسحبوا نفس الطابور ويخصموا الرصيد مرتين)."""
import logging
import os
import time

log = logging.getLogger("bot")

try:
    import fcntl
except ImportError:  # ويندوز: مفيش قفل ملفات POSIX
    fcntl = None


class AlreadyRunning(RuntimeError):
    pass


class InstanceLock:
    """قفل ملف (`<db>.lock`). نظام التشغيل بيفكّه تلقائياً لو العملية وقعت، فمفيش قفل «عالق»."""

    def __init__(self, db_path: str):
        self.path = f"{db_path}.lock"
        self._fh = None

    def acquire(self, wait: float = 0, poll: float = 1.0) -> None:
        """wait: ثواني نحاول فيها لو النسخة القديمة لسه بتقفل (وقت النشر على Railway). 0 = نقع على طول."""
        if fcntl is None:
            log.warning("instance lock not supported on this OS — make sure only one bot runs per database")
            return
        fh = open(self.path, "a+")
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() < deadline:
                    log.info("waiting for the previous instance to release %s …", self.path)
                    time.sleep(poll)
                    continue
                fh.seek(0)
                owner = fh.read().strip() or "unknown"
                fh.close()
                raise AlreadyRunning(f"another bot process (pid {owner}) already holds {self.path}") from None
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self._fh = fh

    def release(self) -> None:
        if self._fh is not None:
            self._fh.close()  # بيفك القفل
            self._fh = None
