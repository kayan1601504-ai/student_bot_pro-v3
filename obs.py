"""رقم المشروع في كل سطر لوج يخص مشروع (من غير ما نمرّره يدوياً لكل دالة)."""
import contextvars
import logging

# المهمة (job) والمشروع (project) نفس الرقم في البوت ده: كل مشروع ليه مهمة واحدة.
current_job: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_job", default=None)

_installed = False


def install() -> None:
    """بيضيف `job_tag` لكل LogRecord. الـ ContextVar بيتوارث في المهام المتفرعة (أقسام البحث)."""
    global _installed
    if _installed:
        return
    old = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        rec = old(*args, **kwargs)
        pid = current_job.get()
        rec.job_tag = f"[job={pid} project={pid}] " if pid is not None else ""
        return rec

    logging.setLogRecordFactory(factory)
    _installed = True


LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(job_tag)s%(message)s"
