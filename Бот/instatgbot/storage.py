"""Durable, owner-scoped posts and conversation state backed by SQLite."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .duplicates import fingerprint


PLATFORMS = {"instagram", "vk", "max", "youtube", "telegram", "facebook"}
EDITABLE = {"draft", "queued", "blocked", "failed"}
POST_STATUSES = EDITABLE | {"processing", "published", "unknown", "cancelled"}
TARGET_STATUSES = {"pending", "blocked", "published", "failed", "unknown"}


class DuplicatePostError(ValueError):
    """A selected platform already has this exact video."""

    def __init__(self, matches: list[dict]):
        self.matches = matches
        super().__init__("Видео уже есть в истории или очереди выбранной площадки")


def utc_iso(value: str | datetime) -> str:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Время должно содержать часовой пояс")
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def now_iso() -> str:
    return utc_iso(datetime.now(timezone.utc))


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _db(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    file_id TEXT NOT NULL,
                    media_path TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    caption TEXT NOT NULL DEFAULT '',
                    scheduled_at TEXT,
                    timezone TEXT NOT NULL DEFAULT 'Europe/Moscow',
                    platforms TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS posts_due ON posts(status, scheduled_at);
                CREATE INDEX IF NOT EXISTS posts_owner ON posts(owner_id, id);
                CREATE TABLE IF NOT EXISTS targets (
                    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
                    platform TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    url TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(post_id, platform)
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    owner_id INTEGER PRIMARY KEY,
                    step TEXT NOT NULL,
                    post_id INTEGER,
                    data TEXT NOT NULL DEFAULT '{}'
                );
            """)
            # Старые подтверждения не разрешают публикацию после подключения площадки.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(targets)")}
            if "approved" not in columns:
                db.execute("ALTER TABLE targets ADD COLUMN approved INTEGER NOT NULL DEFAULT 0")
            if "duplicate_allowed" not in columns:
                db.execute("ALTER TABLE targets ADD COLUMN duplicate_allowed INTEGER NOT NULL DEFAULT 0")
            post_columns = {row["name"] for row in db.execute("PRAGMA table_info(posts)")}
            for name, kind in (("media_sha256", "TEXT"), ("media_size", "INTEGER"), ("media_mtime_ns", "INTEGER")):
                if name not in post_columns:
                    db.execute(f"ALTER TABLE posts ADD COLUMN {name} {kind}")

    @staticmethod
    def _media_digest(db: sqlite3.Connection, post) -> str | None:
        path = post["media_path"]
        if not path:
            return None
        # A published or uncertain upload describes the bytes sent at that time.
        # Keep its recorded fingerprint even if the local file later changes.
        if post["media_sha256"] and (
            post["status"] in {"published", "unknown"}
            or ("target_status" in post.keys() and post["target_status"] in {"published", "unknown"})
        ):
            return post["media_sha256"]
        try:
            stat = Path(path).stat()
        except OSError:
            # Keep the fingerprint of a previously published file even if it was removed.
            return post["media_sha256"]
        if (post["media_sha256"] and post["media_size"] == stat.st_size
                and post["media_mtime_ns"] == stat.st_mtime_ns):
            return post["media_sha256"]
        result = fingerprint(path)
        if result is None:
            return None
        digest, size, mtime_ns = result
        db.execute("UPDATE posts SET media_sha256=?,media_size=?,media_mtime_ns=? WHERE id=?",
                   (digest, size, mtime_ns, post["id"]))
        return digest

    def _find_duplicates(self, db: sqlite3.Connection, post, platforms) -> list[dict]:
        platforms = sorted(set(platforms))
        if not platforms or not post["media_path"]:
            return []
        if set(platforms) - PLATFORMS:
            raise ValueError("Неизвестная площадка")
        digest = self._media_digest(db, post)
        if not digest:
            raise ValueError("Не удалось прочитать видео для проверки дублей")
        marks = ",".join("?" for _ in platforms)
        rows = db.execute(f"""
            SELECT p.*, t.platform AS match_platform, t.status AS target_status, t.url AS target_url
            FROM posts p JOIN targets t ON t.post_id=p.id
            WHERE p.owner_id=? AND p.id<>? AND t.platform IN ({marks}) AND p.media_path!=''
              AND (t.status IN ('published','unknown')
                   OR (p.status IN ('queued','processing') AND t.status='pending'))
            ORDER BY p.id, t.platform
        """, (post["owner_id"], post["id"], *platforms)).fetchall()
        matches = []
        digests = {}
        for row in rows:
            if row["id"] not in digests:
                digests[row["id"]] = self._media_digest(db, row)
            if digests[row["id"]] == digest:
                status = row["target_status"] if row["target_status"] != "pending" else row["status"]
                matches.append({"post_id": row["id"], "platform": row["match_platform"],
                                "status": status, "url": row["target_url"],
                                "scheduled_at": row["scheduled_at"]})
        return matches

    def find_duplicates(self, post_id: int, owner_id: int, platforms) -> list[dict]:
        """Find exact video duplicates on selected platforms for this owner."""
        with self._db() as db:
            # Fingerprint caching may write; serialize with scheduling transactions.
            db.execute("BEGIN IMMEDIATE")
            post = db.execute("SELECT * FROM posts WHERE id=? AND owner_id=?",
                              (post_id, owner_id)).fetchone()
            return self._find_duplicates(db, post, platforms) if post else []

    @staticmethod
    def _post(db: sqlite3.Connection, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        post = dict(row)
        post["platforms"] = json.loads(post["platforms"])
        post["targets"] = [dict(target) for target in db.execute(
            "SELECT * FROM targets WHERE post_id=? ORDER BY platform", (post["id"],)
        )]
        return post

    def create_post(self, owner_id: int, chat_id: int, file_id: str,
                    media_path: str, file_name: str, caption: str = "") -> int:
        stamp = now_iso()
        with self._db() as db:
            cursor = db.execute("""
                INSERT INTO posts(owner_id,chat_id,file_id,media_path,file_name,caption,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?)
            """, (owner_id, chat_id, file_id, str(media_path), file_name, caption, stamp, stamp))
            return int(cursor.lastrowid)

    def get_post(self, post_id: int, owner_id: int) -> dict | None:
        with self._db() as db:
            return self._post(db, db.execute(
                "SELECT * FROM posts WHERE id=? AND owner_id=?", (post_id, owner_id)
            ).fetchone())

    def update_post(self, post_id: int, owner_id: int, **fields) -> bool:
        if not fields or set(fields) - {"caption", "scheduled_at", "timezone", "platforms"}:
            raise ValueError("Недопустимые поля публикации")
        fields = dict(fields)
        if "caption" in fields and not isinstance(fields["caption"], str):
            raise ValueError("Описание должно быть текстом")
        if "timezone" in fields:
            from zoneinfo import ZoneInfo
            ZoneInfo(fields["timezone"])
        if fields.get("scheduled_at") is not None:
            fields["scheduled_at"] = utc_iso(fields["scheduled_at"])
        if "platforms" in fields:
            platforms = fields["platforms"]
            if not isinstance(platforms, list) or any(p not in PLATFORMS for p in platforms):
                raise ValueError("Неизвестная площадка")
            fields["platforms"] = json.dumps(list(dict.fromkeys(platforms)))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM posts WHERE id=? AND owner_id=?",
                             (post_id, owner_id)).fetchone()
            if row is None or row["status"] not in EDITABLE:
                return False
            # Editing pauses the queued job until it is scheduled again.
            fields.update(status="draft", updated_at=now_iso())
            assignments = ",".join(f"{field}=?" for field in fields)
            db.execute(f"UPDATE posts SET {assignments} WHERE id=? AND owner_id=?",
                       (*fields.values(), post_id, owner_id))
            return True

    def list_posts(self, owner_id: int, history: bool = False, limit: int = 20, offset: int = 0,
                   platform: str | None = None) -> list[dict]:
        if platform is not None and platform not in PLATFORMS | {"all", "unassigned"}:
            raise ValueError("Неизвестная площадка")
        statuses = ("published", "cancelled", "failed", "unknown") if history else (
            "draft", "queued", "processing", "blocked")
        marks = ",".join("?" for _ in statuses)
        condition, args = "", []
        if platform == "unassigned":
            condition = " AND json_array_length(platforms)=0"
        elif platform and platform != "all":
            condition = " AND EXISTS (SELECT 1 FROM json_each(posts.platforms) WHERE value=?)"
            args.append(platform)
        order = "scheduled_at IS NULL, scheduled_at ASC, id DESC" if platform else "id DESC"
        with self._db() as db:
            rows = db.execute(f"""
                SELECT * FROM posts WHERE owner_id=? AND status IN ({marks}) {condition}
                ORDER BY {order} LIMIT ? OFFSET ?
            """, (owner_id, *statuses, *args, max(1, min(int(limit), 100)), max(0, int(offset)))).fetchall()
            return [self._post(db, row) for row in rows]

    def queue_counts(self, owner_id: int) -> dict[str, int]:
        statuses = "('draft','queued','processing','blocked')"
        counts = dict.fromkeys(PLATFORMS | {"all", "unassigned"}, 0)
        with self._db() as db:
            counts["all"] = db.execute(f"SELECT count(*) FROM posts WHERE owner_id=? AND status IN {statuses}", (owner_id,)).fetchone()[0]
            counts["unassigned"] = db.execute(f"SELECT count(*) FROM posts WHERE owner_id=? AND status IN {statuses} AND json_array_length(platforms)=0", (owner_id,)).fetchone()[0]
            for key, count in db.execute(f"""SELECT j.value,count(DISTINCT p.id) FROM posts p, json_each(p.platforms) j
                    WHERE p.owner_id=? AND p.status IN {statuses} GROUP BY j.value""", (owner_id,)):
                if key in PLATFORMS:
                    counts[key] = count
        return counts

    def schedule(self, post_id: int, owner_id: int, approved_platforms=(), allow_duplicates=()) -> bool:
        approved_platforms = set(approved_platforms)
        allow_duplicates = set(allow_duplicates)
        if approved_platforms - PLATFORMS:
            raise ValueError("Неизвестная площадка подтверждения")
        if allow_duplicates - PLATFORMS:
            raise ValueError("Неизвестная площадка повтора")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE id=? AND owner_id=?", (post_id, owner_id)).fetchone()
            post = self._post(db, row)
            if post is None or post["status"] not in EDITABLE:
                return False
            if not post["scheduled_at"] or post["scheduled_at"] <= now_iso():
                raise ValueError("Выберите время в будущем")
            if not post["platforms"]:
                raise ValueError("Выберите хотя бы одну площадку")
            if not post["media_path"]:
                if not set(post["platforms"]) <= {"telegram", "vk", "facebook"} or not post["caption"].strip():
                    raise ValueError("Для текстового поста выберите Telegram, VK или Facebook и добавьте текст")
            elif not Path(post["media_path"]).is_file():
                raise ValueError("Видеофайл отсутствует на диске")
            if any(target["status"] == "unknown" for target in post["targets"]):
                raise ValueError("Сначала проверьте результат предыдущей отправки")
            matches = self._find_duplicates(db, row, post["platforms"])
            conflicts = [match for match in matches if match["platform"] not in allow_duplicates]
            if conflicts:
                raise DuplicatePostError(conflicts)
            stamp = now_iso()
            for platform in post["platforms"]:
                db.execute("""
                    INSERT INTO targets(post_id,platform,status,approved,duplicate_allowed,updated_at)
                    VALUES(?,?,'pending',?,?,?)
                    ON CONFLICT(post_id,platform) DO UPDATE SET
                    status=CASE WHEN targets.status='published' THEN 'published' ELSE 'pending' END,
                    approved=excluded.approved,duplicate_allowed=excluded.duplicate_allowed,
                    error=NULL,updated_at=excluded.updated_at
                """, (post_id, platform, int(platform in approved_platforms), int(platform in allow_duplicates), stamp))
            marks = ",".join("?" for _ in post["platforms"])
            db.execute(f"DELETE FROM targets WHERE post_id=? AND platform NOT IN ({marks}) AND status!='published'",
                       (post_id, *post["platforms"]))
            db.execute("UPDATE posts SET status='queued',updated_at=? WHERE id=?", (stamp, post_id))
            return True

    def cancel(self, post_id: int, owner_id: int) -> bool:
        with self._db() as db:
            marks = ",".join("?" for _ in EDITABLE)
            cursor = db.execute(f"UPDATE posts SET status='cancelled',updated_at=? WHERE id=? AND owner_id=? AND status IN ({marks})",
                                (now_iso(), post_id, owner_id, *EDITABLE))
            return cursor.rowcount == 1

    def claim_due(self, now_iso: str) -> dict | None:
        stamp = utc_iso(now_iso)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE status='queued' AND scheduled_at<=? ORDER BY scheduled_at,id LIMIT 1",
                             (stamp,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE posts SET status='processing',updated_at=? WHERE id=?", (stamp, row["id"]))
            post = self._post(db, row)
            post["status"] = "processing"
            return post

    def finish_target(self, post_id: int, platform: str, status: str,
                      error: str | None = None, url: str | None = None) -> None:
        if status not in TARGET_STATUSES or platform not in PLATFORMS:
            raise ValueError("Недопустимый статус площадки")
        with self._db() as db:
            db.execute("UPDATE targets SET status=?,error=?,url=?,updated_at=? WHERE post_id=? AND platform=?",
                       (status, error, url, now_iso(), post_id, platform))

    def reconcile_published_target(self, post_id: int, platform: str, url: str) -> None:
        """Зафиксировать проверенную публикацию и вернуть остальные цели в очередь редактирования."""
        if platform not in PLATFORMS:
            raise ValueError("Неизвестная площадка")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            post = db.execute("SELECT status FROM posts WHERE id=?", (post_id,)).fetchone()
            target = db.execute("SELECT status,url FROM targets WHERE post_id=? AND platform=?", (post_id, platform)).fetchone()
            if not post or not target or post["status"] not in {"unknown", "blocked", "failed"}:
                raise ValueError("Запись сейчас нельзя сверить")
            if target["status"] == "published" and target["url"] == url:
                pass
            elif target["status"] in {"unknown", "blocked"}:
                db.execute("UPDATE targets SET status='published',url=?,error=NULL,updated_at=? WHERE post_id=? AND platform=?",
                           (url, now_iso(), post_id, platform))
            else:
                raise ValueError("Статус площадки изменился")
            statuses = [r[0] for r in db.execute("SELECT status FROM targets WHERE post_id=?", (post_id,))]
            status = "unknown" if "unknown" in statuses else "published" if all(s == "published" for s in statuses) else "blocked"
            db.execute("UPDATE posts SET status=?,updated_at=? WHERE id=?", (status, now_iso(), post_id))

    def finish_post(self, post_id: int, status: str) -> None:
        if status not in POST_STATUSES:
            raise ValueError("Недопустимый статус публикации")
        with self._db() as db:
            db.execute("UPDATE posts SET status=?,updated_at=? WHERE id=?", (status, now_iso(), post_id))

    def recover_interrupted(self) -> int:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp = now_iso()
            db.execute("UPDATE targets SET status='unknown',error='Работа прервана. Проверьте площадку перед повтором.',updated_at=? WHERE status='pending' AND post_id IN (SELECT id FROM posts WHERE status='processing')", (stamp,))
            cursor = db.execute("UPDATE posts SET status='unknown',updated_at=? WHERE status='processing'", (stamp,))
            return cursor.rowcount

    def set_state(self, owner_id: int, step: str, post_id: int | None = None,
                  data: dict | None = None) -> None:
        with self._db() as db:
            if post_id is not None and db.execute("SELECT 1 FROM posts WHERE id=? AND owner_id=?",
                                                  (post_id, owner_id)).fetchone() is None:
                raise ValueError("Публикация не найдена")
            db.execute("""INSERT INTO conversations(owner_id,step,post_id,data) VALUES(?,?,?,?)
                ON CONFLICT(owner_id) DO UPDATE SET step=excluded.step,post_id=excluded.post_id,data=excluded.data
            """, (owner_id, step, post_id, json.dumps(data or {}, ensure_ascii=False)))

    def get_state(self, owner_id: int) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM conversations WHERE owner_id=?", (owner_id,)).fetchone()
            if row is None:
                return None
            state = dict(row)
            state["data"] = json.loads(state["data"])
            return state

    def clear_state(self, owner_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM conversations WHERE owner_id=?", (owner_id,))
