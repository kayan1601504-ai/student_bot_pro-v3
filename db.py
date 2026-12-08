"""قاعدة البيانات (SQLite): المستخدمين، الأكواد، الرصيد، المشاريع."""
import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # من غير حروف بتتلخبط (0/O و1/I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    tg_id INTEGER PRIMARY KEY,
    name TEXT, username TEXT,
    trial_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS codes(
    code TEXT PRIMARY KEY,
    package TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    note TEXT,
    created_at TEXT,
    redeemed_by INTEGER,
    redeemed_at TEXT
);
CREATE TABLE IF NOT EXISTS wallet(
    tg_id INTEGER NOT NULL,
    package TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tg_id, package)
);
CREATE TABLE IF NOT EXISTS projects(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER NOT NULL,
    package TEXT NOT NULL,
    subject TEXT, topic TEXT, names TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    is_trial INTEGER NOT NULL DEFAULT 0,
    reviews_used INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT, finished_at TEXT
);
-- محاولات محظورة (أكواد غلط، أفكار) بتتخزن هنا عشان تفضل شغالة بعد إعادة التشغيل
CREATE TABLE IF NOT EXISTS throttle(
    tg_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS throttle_lookup ON throttle(tg_id, kind, ts);
-- سجل دائم لإجراءات الإدارة والاستردادات (اللوج لوحده بيتمسح مع الدوران)
-- التذكير الشهري: تاريخ الاستحقاق محفوظ فيستمر بعد إعادة التشغيل. payload = أسئلة التدريب (الملفات بتتمسح بعد KEEP_DAYS)
CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL UNIQUE,
    tg_id INTEGER NOT NULL,
    chat_id INTEGER,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending / sent / blocked / failed
    attempts INTEGER NOT NULL DEFAULT 0,
    payload TEXT,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders(status, due_at);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor INTEGER,            -- أيدي الأدمن، أو 0 لو النظام نفسه (استرداد تلقائي)
    action TEXT NOT NULL,
    target TEXT,
    detail TEXT
);
"""

ACTIVE = ("queued", "running")

# أعمدة اتضافت بعد الإصدار الأول — بتتضاف تلقائياً لقواعد البيانات القديمة من غير ما تمسح حاجة
MIGRATIONS = {
    "users": {"banned": "INTEGER NOT NULL DEFAULT 0"},
    "projects": {
        "chat_id": "INTEGER",
        "lang": "TEXT NOT NULL DEFAULT 'ar'",
        "theme": "TEXT NOT NULL DEFAULT 'navy'",
        "rating": "INTEGER",
        "delivery": "TEXT",  # حالة تسليم كل ملف (JSON) عشان نعرف ناقص إيه لو الإرسال اتقطع
        "cover_edits": "INTEGER NOT NULL DEFAULT 0",  # تعديل الغلاف المجاني (مرة واحدة)
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_code(code: str) -> str:
    return "".join(code.split()).upper()


class Database:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            # WAL = قراية وكتابة في نفس الوقت من غير ما نوقف بعض، و busy_timeout بدل ما نرمي
            # "database is locked" فوراً لو حد تاني بيكتب.
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
            for table, columns in MIGRATIONS.items():
                have = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                for name, ddl in columns.items():
                    if name not in have:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            self.conn.commit()

    def _run(self, sql: str, args: tuple = ()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple = ()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    # ---------- المستخدمين ----------
    def upsert_user(self, tg_id: int, name: str, username: str | None) -> None:
        self._run(
            "INSERT INTO users(tg_id,name,username,created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(tg_id) DO UPDATE SET name=excluded.name, username=excluded.username",
            (tg_id, name, username, _now()),
        )

    def trial_used(self, tg_id: int) -> bool:
        row = self._one("SELECT trial_used FROM users WHERE tg_id=?", (tg_id,))
        return bool(row and row["trial_used"])

    def mark_trial_used(self, tg_id: int) -> bool:
        """True لو دي أول مرة (ذرّي) — يمنع استخدام التجربة مرتين."""
        with self._tx() as c:
            c.execute("INSERT OR IGNORE INTO users(tg_id, created_at) VALUES(?,?)", (tg_id, _now()))
            return c.execute("UPDATE users SET trial_used=1 WHERE tg_id=? AND trial_used=0", (tg_id,)).rowcount == 1

    def reset_trial(self, tg_id: int) -> None:
        self._run("UPDATE users SET trial_used=0 WHERE tg_id=?", (tg_id,))

    # ---------- الأكواد ----------
    def create_codes(self, package: str, count: int, qty: int = 1, note: str = "") -> list[str]:
        out: list[str] = []
        with self.lock:
            while len(out) < count:
                raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
                code = f"BK-{raw[:4]}-{raw[4:]}"
                try:
                    self.conn.execute(
                        "INSERT INTO codes(code,package,qty,note,created_at) VALUES(?,?,?,?,?)",
                        (code, package, qty, note, _now()),
                    )
                    out.append(code)
                except sqlite3.IntegrityError:
                    continue
            self.conn.commit()
        return out

    def redeem_code(self, tg_id: int, code: str) -> tuple[str, int] | None:
        """بيرجع (package, qty) لو الكود سليم وغير مستخدم، وإلا None. العملية كلها ذرّية."""
        code = normalize_code(code)
        with self._tx() as c:  # استخدام الكود وإضافة الرصيد في معاملة واحدة
            cur = c.execute(
                "UPDATE codes SET redeemed_by=?, redeemed_at=? WHERE code=? AND redeemed_by IS NULL",
                (tg_id, _now(), code),
            )
            if cur.rowcount != 1:
                return None
            row = c.execute("SELECT package, qty FROM codes WHERE code=?", (code,)).fetchone()
            c.execute(
                "INSERT INTO wallet(tg_id,package,qty) VALUES(?,?,?) "
                "ON CONFLICT(tg_id,package) DO UPDATE SET qty=qty+excluded.qty",
                (tg_id, row["package"], row["qty"]),
            )
            return row["package"], row["qty"]

    # ---------- الرصيد ----------
    def wallet(self, tg_id: int) -> dict[str, int]:
        rows = self._all("SELECT package, qty FROM wallet WHERE tg_id=? AND qty>0", (tg_id,))
        return {r["package"]: r["qty"] for r in rows}

    def add_credit(self, tg_id: int, package: str, qty: int = 1) -> None:
        self._run(
            "INSERT INTO wallet(tg_id,package,qty) VALUES(?,?,?) "
            "ON CONFLICT(tg_id,package) DO UPDATE SET qty=qty+excluded.qty",
            (tg_id, package, qty),
        )

    def consume_credit(self, tg_id: int, package: str) -> bool:
        return self._run(
            "UPDATE wallet SET qty=qty-1 WHERE tg_id=? AND package=? AND qty>0", (tg_id, package)
        ).rowcount == 1

    # ---------- المشاريع ----------
    def create_project(self, tg_id: int, package: str, subject: str, topic: str, names: str, is_trial: bool) -> int:
        cur = self._run(
            "INSERT INTO projects(tg_id,package,subject,topic,names,is_trial,created_at) VALUES(?,?,?,?,?,?,?)",
            (tg_id, package, subject, topic, names, int(is_trial), _now()),
        )
        return cur.lastrowid

    def get_project(self, pid: int):
        return self._one("SELECT * FROM projects WHERE id=?", (pid,))

    def set_status(self, pid: int, status: str, error: str | None = None) -> None:
        finished = _now() if status in ("done", "failed") else None
        self._run("UPDATE projects SET status=?, error=?, finished_at=? WHERE id=?", (status, error, finished, pid))

    def active_projects(self, limit: int = 15):
        """المشاريع الشغالة/المستنية (للوحة الإدارة)، الأقدم الأول."""
        return self._all(
            "SELECT id, tg_id, package, subject, topic, status, is_trial, created_at FROM projects "
            "WHERE status IN ('queued','running') ORDER BY id LIMIT ?", (limit,))

    def active_project(self, tg_id: int):
        return self._one(
            "SELECT * FROM projects WHERE tg_id=? AND status IN ('queued','running') LIMIT 1", (tg_id,)
        )

    def list_projects(self, tg_id: int, limit: int = 5):
        return self._all("SELECT * FROM projects WHERE tg_id=? ORDER BY id DESC LIMIT ?", (tg_id, limit))

    def bump_review(self, pid: int, limit: int = 3) -> bool:
        return self._run(
            "UPDATE projects SET reviews_used=reviews_used+1 WHERE id=? AND reviews_used<?", (pid, limit)
        ).rowcount == 1

    def refund_review(self, pid: int) -> None:
        self._run("UPDATE projects SET reviews_used=MAX(reviews_used-1,0) WHERE id=?", (pid,))
        self.audit(0, "refund_review", pid)

    # ---------- دورة حياة المشروع (كل عملية فيها رصيد ذرّية) ----------
    @contextmanager
    def _tx(self):
        with self.lock:
            try:
                yield self.conn
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise

    def start_project(self, tg_id: int, chat_id: int, package: str, subject: str, topic: str, names: str,
                      is_trial: bool, lang: str = "ar", theme: str = "navy") -> int | None:
        """بيخصم الرصيد (أو التجربة) ويسجّل المشروع في خطوة واحدة. None لو مفيش رصيد أو فيه مشروع شغال."""
        with self._tx() as c:
            if c.execute("SELECT 1 FROM projects WHERE tg_id=? AND status IN ('queued','running')", (tg_id,)).fetchone():
                return None
            if is_trial:
                c.execute("INSERT OR IGNORE INTO users(tg_id, created_at) VALUES(?,?)", (tg_id, _now()))
                cur = c.execute("UPDATE users SET trial_used=1 WHERE tg_id=? AND trial_used=0", (tg_id,))
            else:
                cur = c.execute("UPDATE wallet SET qty=qty-1 WHERE tg_id=? AND package=? AND qty>0", (tg_id, package))
            if cur.rowcount != 1:
                return None
            return c.execute(
                "INSERT INTO projects(tg_id,chat_id,package,subject,topic,names,is_trial,lang,theme,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (tg_id, chat_id, package, subject, topic, names, int(is_trial), lang, theme, _now()),
            ).lastrowid

    def audit(self, actor: int, action: str, target: str = "", detail: str = "") -> None:
        self._run("INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
                  (_now(), actor, action, str(target), detail[:500]))

    def audit_rows(self, limit: int = 50):
        return self._all("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))

    # ---------- تعديل الغلاف المجاني ----------
    def use_cover_edit(self, pid: int, limit: int = 1) -> bool:
        """ذرّي: بيحجز التعديل المجاني. False لو اتستخدم."""
        return self._run("UPDATE projects SET cover_edits=cover_edits+1 WHERE id=? AND cover_edits<?",
                         (pid, limit)).rowcount == 1

    def refund_cover_edit(self, pid: int) -> None:
        self._run("UPDATE projects SET cover_edits=MAX(cover_edits-1,0) WHERE id=?", (pid,))

    def set_names(self, pid: int, names: str) -> None:
        self._run("UPDATE projects SET names=? WHERE id=?", (names, pid))

    # ---------- التذكير الشهري ----------
    def schedule_reminder(self, pid: int, tg_id: int, chat_id: int, due_at: str, payload: str = "") -> bool:
        """بيسجّل تذكير واحد لكل مشروع (UNIQUE). False لو كان متسجّل قبل كده."""
        cur = self._run("INSERT OR IGNORE INTO reminders(project_id,tg_id,chat_id,due_at,payload) VALUES(?,?,?,?,?)",
                        (pid, tg_id, chat_id, due_at, payload))
        return cur.rowcount == 1

    def due_reminders(self, now_iso: str, limit: int = 20):
        return self._all("SELECT * FROM reminders WHERE status='pending' AND due_at<=? ORDER BY due_at LIMIT ?",
                         (now_iso, limit))

    def get_reminder(self, rid: int):
        return self._one("SELECT * FROM reminders WHERE id=?", (rid,))

    def reminder_for(self, pid: int):
        return self._one("SELECT * FROM reminders WHERE project_id=?", (pid,))

    def mark_reminder(self, rid: int, status: str) -> None:
        self._run("UPDATE reminders SET status=?, sent_at=? WHERE id=?",
                  (status, _now() if status == "sent" else None, rid))

    def bump_reminder_attempt(self, rid: int, max_attempts: int = 5) -> None:
        """محاولة فاشلة مؤقتة: بعد max_attempts بنقفلها failed بدل ما تفضل تتكرر للأبد."""
        self._run("UPDATE reminders SET attempts=attempts+1, status=CASE WHEN attempts+1>=? THEN 'failed' ELSE status END "
                  "WHERE id=?", (max_attempts, rid))

    def requeue(self, pid: int) -> bool:
        """running → queued بدون ما الرصيد يتحرك: للإيقاف الآمن، المشروع يكمل بعد التشغيل."""
        return self._run("UPDATE projects SET status='queued' WHERE id=? AND status='running'", (pid,)).rowcount == 1

    def claim(self, pid: int) -> bool:
        """queued → running. False لو الطلب اتلغى قبل ما دوره ييجي."""
        return self._run("UPDATE projects SET status='running' WHERE id=? AND status='queued'", (pid,)).rowcount == 1

    def _close_and_refund(self, pid: int, status: str, error: str | None, allowed: tuple[str, ...]) -> bool:
        with self._tx() as c:
            marks = ",".join("?" * len(allowed))
            cur = c.execute(
                f"UPDATE projects SET status=?, error=?, finished_at=? WHERE id=? AND status IN ({marks})",
                (status, error, _now(), pid, *allowed),
            )
            if cur.rowcount != 1:
                return False  # اتقفل قبل كده: مانرجّعش الرصيد مرتين
            r = c.execute("SELECT tg_id, package, is_trial FROM projects WHERE id=?", (pid,)).fetchone()
            if r["is_trial"]:
                c.execute("UPDATE users SET trial_used=0 WHERE tg_id=?", (r["tg_id"],))
            else:
                c.execute(
                    "INSERT INTO wallet(tg_id,package,qty) VALUES(?,?,1) "
                    "ON CONFLICT(tg_id,package) DO UPDATE SET qty=qty+1",
                    (r["tg_id"], r["package"]),
                )
            # الاسترداد بيتسجّل في نفس المعاملة: مفيش استرداد من غير أثر
            c.execute("INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
                      (_now(), 0, "refund", str(pid), f"{status} tg={r['tg_id']} package={r['package']} "
                       f"trial={r['is_trial']} {error or ''}"[:500]))
            return True

    def fail_and_refund(self, pid: int, error: str) -> bool:
        return self._close_and_refund(pid, "failed", error, ACTIVE)

    def cancel_queued(self, pid: int, tg_id: int) -> bool:
        proj = self.get_project(pid)
        if not proj or proj["tg_id"] != tg_id:
            return False
        return self._close_and_refund(pid, "cancelled", None, ("queued",))

    def queue_position(self, pid: int) -> int:
        return self._one("SELECT COUNT(*) FROM projects WHERE status='queued' AND id<=?", (pid,))[0]

    def recover(self) -> tuple[list, list]:
        """بعد إعادة التشغيل: المستني يرجع للطابور، واللي كان شغال يتلغى ويرجع رصيده."""
        interrupted = self._all("SELECT * FROM projects WHERE status='running'")
        for r in interrupted:
            self.fail_and_refund(r["id"], "bot restarted")
        queued = self._all("SELECT * FROM projects WHERE status='queued' ORDER BY id")
        return list(queued), list(interrupted)

    def rate(self, pid: int, tg_id: int, stars: int) -> bool:
        return self._run(
            "UPDATE projects SET rating=? WHERE id=? AND tg_id=? AND status='done'", (stars, pid, tg_id)
        ).rowcount == 1

    def set_delivery(self, pid: int, status: dict[str, str]) -> None:
        """حالة تسليم كل ملف (sent / failed) — عشان نعرف ناقص إيه لو الإرسال اتقطع في النص."""
        self._run("UPDATE projects SET delivery=? WHERE id=?", (json.dumps(status, ensure_ascii=False), pid))

    def delivery(self, pid: int) -> dict[str, str]:
        row = self._one("SELECT delivery FROM projects WHERE id=?", (pid,))
        try:
            return json.loads(row["delivery"]) if row and row["delivery"] else {}
        except ValueError:  # بيانات قديمة/بايظة ما توقفش حاجة
            return {}

    # ---------- حدود المحاولات (أكواد غلط، أفكار) — متخزنة عشان تفضل بعد إعادة التشغيل ----------
    def throttle_count(self, tg_id: int, kind: str, since: float) -> int:
        """عدد المحاولات من وقت `since` (time.time) وبيشيل اللي خرج بره المدة."""
        with self._tx() as c:
            c.execute("DELETE FROM throttle WHERE tg_id=? AND kind=? AND ts<?", (tg_id, kind, since))
            return c.execute("SELECT COUNT(*) FROM throttle WHERE tg_id=? AND kind=? AND ts>=?",
                             (tg_id, kind, since)).fetchone()[0]

    def throttle_hit(self, tg_id: int, kind: str, ts: float) -> None:
        self._run("INSERT INTO throttle(tg_id,kind,ts) VALUES(?,?,?)", (tg_id, kind, ts))

    def throttle_clear(self, tg_id: int, kind: str) -> None:
        self._run("DELETE FROM throttle WHERE tg_id=? AND kind=?", (tg_id, kind))

    # ---------- الإدارة ----------
    def is_banned(self, tg_id: int) -> bool:
        row = self._one("SELECT banned FROM users WHERE tg_id=?", (tg_id,))
        return bool(row and row["banned"])

    def set_banned(self, tg_id: int, banned: bool) -> None:
        with self._tx() as c:
            c.execute("INSERT OR IGNORE INTO users(tg_id, created_at) VALUES(?,?)", (tg_id, _now()))
            c.execute("UPDATE users SET banned=? WHERE tg_id=?", (int(banned), tg_id))

    def get_user(self, tg_id: int):
        return self._one("SELECT * FROM users WHERE tg_id=?", (tg_id,))

    def all_user_ids(self) -> list[int]:
        return [r["tg_id"] for r in self._all("SELECT tg_id FROM users WHERE banned=0")]

    def unused_codes(self, limit: int = 30):
        return self._all("SELECT * FROM codes WHERE redeemed_by IS NULL ORDER BY created_at DESC LIMIT ?", (limit,))

    def revoke_code(self, code: str) -> bool:
        """بيلغي كود لسه ماتستخدمش."""
        return self._run("DELETE FROM codes WHERE code=? AND redeemed_by IS NULL", (normalize_code(code),)).rowcount == 1

    def redeemed_by_package(self) -> dict[str, int]:
        rows = self._all("SELECT package, SUM(qty) AS n FROM codes WHERE redeemed_by IS NOT NULL GROUP BY package")
        return {r["package"]: r["n"] for r in rows}

    def backup_to(self, path: str) -> None:
        with self.lock:
            target = sqlite3.connect(path)
            try:
                self.conn.backup(target)
            finally:
                target.close()

    def stats(self) -> dict:
        def n(sql: str, args: tuple = ()):
            return self._one(sql, args)[0]

        today = _now()[:10]
        return {
            "users": n("SELECT COUNT(*) FROM users"),
            "users_today": n("SELECT COUNT(*) FROM users WHERE created_at LIKE ?", (today + "%",)),
            "codes_total": n("SELECT COUNT(*) FROM codes"),
            "codes_redeemed": n("SELECT COUNT(*) FROM codes WHERE redeemed_by IS NOT NULL"),
            "projects_done": n("SELECT COUNT(*) FROM projects WHERE status='done'"),
            "projects_today": n("SELECT COUNT(*) FROM projects WHERE created_at LIKE ?", (today + "%",)),
            "projects_failed": n("SELECT COUNT(*) FROM projects WHERE status='failed'"),
            "projects_active": n("SELECT COUNT(*) FROM projects WHERE status IN ('queued','running')"),
            "rating_avg": n("SELECT ROUND(AVG(rating),1) FROM projects WHERE rating IS NOT NULL"),
            "rating_count": n("SELECT COUNT(rating) FROM projects"),
        }
