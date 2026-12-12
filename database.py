"""
database.py — SQLite database layer for YouTubeScheduler.
Uses aiosqlite for async database access.
Tables:
  - media: tracks every video file and its upload status
  - accounts: stores YouTube Channel details (Channel ID, OAuth tokens, folders, timing, privacy)
  - logs: stores error/info log messages
"""

import aiosqlite
import os
from datetime import datetime
import sys


def get_base_dir() -> str:
    """Return the persistent directory where the app is running (e.g. next to the EXE)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


DB_PATH = os.path.join(get_base_dir(), "ytscheduler.db")


async def init_db():
    """Create all tables if they don't already exist."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS media (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                filename         TEXT NOT NULL,
                filepath         TEXT NOT NULL UNIQUE,
                status           TEXT NOT NULL DEFAULT 'pending',
                -- status values: pending | uploading | uploaded | failed
                caption          TEXT,
                youtube_video_id TEXT,
                retry_count      INTEGER NOT NULL DEFAULT 0,
                upload_time      TEXT,
                error_msg        TEXT,
                queued_at        TEXT NOT NULL DEFAULT (datetime('now')),
                account_page_id  TEXT
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                level      TEXT NOT NULL DEFAULT 'INFO',
                message    TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                page_id             TEXT NOT NULL UNIQUE,
                page_name           TEXT NOT NULL DEFAULT 'YouTube Channel',
                access_token        TEXT NOT NULL,
                video_folder        TEXT,
                uploaded_folder     TEXT,
                hashtags            TEXT DEFAULT '#shorts #youtube #viral',
                min_delay_minutes   INTEGER DEFAULT 0,
                max_delay_minutes   INTEGER DEFAULT 1,
                after_upload_action TEXT DEFAULT 'move',
                is_active           INTEGER DEFAULT 1,
                status_message      TEXT DEFAULT 'Idle',
                next_upload_time    TEXT,
                running             INTEGER DEFAULT 0,
                paused              INTEGER DEFAULT 0,
                account_type        TEXT DEFAULT 'youtube',
                profile_pic_url     TEXT,
                session_data        TEXT,
                auto_hashtags       INTEGER DEFAULT 0,
                scheduler_mode      TEXT DEFAULT 'interval',
                daily_target        INTEGER DEFAULT 10,
                max_per_slot        INTEGER DEFAULT 2,
                privacy_status      TEXT DEFAULT 'unlisted',
                category_id         TEXT DEFAULT '22',
                custom_title        TEXT DEFAULT '',
                custom_description  TEXT DEFAULT '',
                created_at          TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        # Migrations for existing DBs if needed
        for col_name, col_def in [
            ("privacy_status", "TEXT DEFAULT 'unlisted'"),
            ("category_id", "TEXT DEFAULT '22'"),
            ("custom_title", "TEXT DEFAULT ''"),
            ("custom_description", "TEXT DEFAULT ''"),
        ]:
            try:
                await db.execute(f"ALTER TABLE accounts ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass

        try:
            await db.execute("ALTER TABLE media ADD COLUMN youtube_video_id TEXT")
        except Exception:
            pass

        await db.commit()


# ── ACCOUNTS helpers ─────────────────────────────────────────────

async def add_account(data: dict) -> int:
    """Insert a new YouTube Channel account. Returns the row id."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO accounts (
                page_id, page_name, access_token, video_folder, uploaded_folder, hashtags,
                min_delay_minutes, max_delay_minutes, after_upload_action, account_type,
                profile_pic_url, session_data, privacy_status, category_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["page_id"],
                data.get("page_name", "YouTube Channel"),
                data["access_token"],
                data.get("video_folder", ""),
                data.get("uploaded_folder", ""),
                data.get("hashtags", "#shorts #youtube #viral"),
                data.get("min_delay_minutes", 0),
                data.get("max_delay_minutes", 1),
                data.get("after_upload_action", "move"),
                "youtube",
                data.get("profile_pic_url", ""),
                data.get("session_data", ""),
                data.get("privacy_status", "unlisted"),
                data.get("category_id", "22"),
            ),
        )
        await db.commit()
        return cursor.lastrowid


async def get_accounts() -> list[dict]:
    """Return all connected YouTube channels with pending & failed video counts."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT a.*,
                   (SELECT COUNT(*) FROM media m WHERE m.account_page_id = a.page_id AND (m.status = 'pending' OR (m.status = 'failed' AND m.retry_count < 3))) AS pending_count,
                   (SELECT COUNT(*) FROM media m WHERE m.account_page_id = a.page_id AND m.status = 'failed' AND m.retry_count >= 3) AS failed_count,
                   (SELECT m.error_msg FROM media m WHERE m.account_page_id = a.page_id AND m.status = 'failed' ORDER BY m.id DESC LIMIT 1) AS last_failed_reason
            FROM accounts a
            ORDER BY a.page_name ASC
        """)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_account(page_id: str) -> dict | None:
    """Return channel data by YouTube Channel ID."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM accounts WHERE page_id=?", (page_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None


async def update_account(page_id: str, data: dict):
    """Update fields of a channel dynamically."""
    if not data:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        keys = [f"{k}=?" for k in data.keys()]
        values = list(data.values())
        values.append(page_id)
        query = f"UPDATE accounts SET {', '.join(keys)} WHERE page_id=?"
        await db.execute(query, tuple(values))
        await db.commit()


async def delete_account(page_id: str):
    """Delete a channel and its associated media from the database."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM accounts WHERE page_id=?", (page_id,))
        await db.execute("DELETE FROM media WHERE account_page_id=?", (page_id,))
        await db.commit()


# ── MEDIA helpers ─────────────────────────────────────────────

def _file_is_newer_than_upload(filepath: str, upload_time_iso: str | None) -> bool:
    """True if the file on disk was created/copied AFTER the recorded upload time (i.e. a brand-new file with a reused name)."""
    if not upload_time_iso:
        return False
    try:
        from datetime import timezone
        uploaded_ts = datetime.fromisoformat(upload_time_iso).replace(tzinfo=timezone.utc).timestamp()
        file_ts = max(os.path.getctime(filepath), os.path.getmtime(filepath))
        return file_ts > uploaded_ts + 5
    except Exception:
        return False


async def add_media(filename: str, filepath: str, account_page_id: str, caption: str = "") -> int:
    """
    Insert a new media record (status=pending). Returns the row id, or 0 if nothing was queued.
    If a record with the same path already exists as 'uploaded' but the file on disk is a NEW copy
    (created after that upload), the old record is reset to 'pending' so the new video is not skipped.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, status, upload_time FROM media WHERE filepath=?", (filepath,)
        )
        existing = await cursor.fetchone()

        if existing is None:
            cursor = await db.execute(
                "INSERT INTO media (filename, filepath, account_page_id, caption) VALUES (?, ?, ?, ?)",
                (filename, filepath, account_page_id, caption),
            )
            await db.commit()
            return cursor.lastrowid

        if existing["status"] == "uploaded" and _file_is_newer_than_upload(filepath, existing["upload_time"]):
            await db.execute(
                """UPDATE media
                   SET status='pending', retry_count=0, error_msg=NULL, upload_time=NULL,
                       youtube_video_id=NULL, caption=?, account_page_id=?, queued_at=datetime('now')
                   WHERE id=?""",
                (caption, account_page_id, existing["id"]),
            )
            await db.commit()
            return existing["id"]

        return 0


async def get_all_media(account_page_id: str = None) -> list[dict]:
    """Return all media records, optionally filtered by channel ID."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if account_page_id:
            cursor = await db.execute(
                "SELECT * FROM media WHERE account_page_id = ? ORDER BY queued_at ASC",
                (account_page_id,),
            )
        else:
            cursor = await db.execute("SELECT * FROM media ORDER BY queued_at ASC")
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_next_pending(account_page_id: str) -> dict | None:
    """Return the oldest pending video, or a failed video eligible for auto-retry (retry_count < 3)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM media WHERE status = 'pending' AND account_page_id = ? ORDER BY queued_at ASC LIMIT 1",
            (account_page_id,),
        )
        row = await cursor.fetchone()
        if row:
            return dict(row)
        cursor = await db.execute(
            "SELECT * FROM media WHERE status = 'failed' AND retry_count < 3 AND account_page_id = ? ORDER BY queued_at ASC LIMIT 1",
            (account_page_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


async def set_media_status(media_id: int, status: str, error_msg: str = None, youtube_video_id: str = None):
    """Update the status of a media item."""
    async with aiosqlite.connect(DB_PATH) as db:
        if status == "uploaded":
            await db.execute(
                "UPDATE media SET status=?, upload_time=?, error_msg=NULL, youtube_video_id=COALESCE(?, youtube_video_id) WHERE id=?",
                (status, datetime.utcnow().isoformat(), youtube_video_id, media_id),
            )
        elif status == "failed":
            await db.execute(
                """UPDATE media
                   SET status=?, retry_count=retry_count+1, error_msg=?
                   WHERE id=?""",
                (status, error_msg or "", media_id),
            )
        else:
            await db.execute(
                "UPDATE media SET status=? WHERE id=?",
                (status, media_id),
            )
        await db.commit()


async def reset_uploading_to_pending():
    """Reset any media stuck in 'uploading' back to 'pending'."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE media SET status='pending' WHERE status='uploading'")
        await db.commit()


async def get_dashboard_stats(account_page_id: str = None) -> dict:
    """Return summary counts for the dashboard, optionally filtered."""
    async with aiosqlite.connect(DB_PATH) as db:
        stats = {}
        for status in ("pending", "uploading", "uploaded", "failed"):
            if account_page_id:
                cursor = await db.execute(
                    "SELECT COUNT(*) FROM media WHERE status=? AND account_page_id=?",
                    (status, account_page_id),
                )
            else:
                cursor = await db.execute(
                    "SELECT COUNT(*) FROM media WHERE status=?", (status,)
                )
            row = await cursor.fetchone()
            stats[status] = row[0] if row else 0

        if account_page_id:
            cursor = await db.execute(
                "SELECT filename, upload_time FROM media WHERE status='uploaded' AND account_page_id=? ORDER BY upload_time DESC LIMIT 1",
                (account_page_id,),
            )
        else:
            cursor = await db.execute(
                "SELECT filename, upload_time FROM media WHERE status='uploaded' ORDER BY upload_time DESC LIMIT 1"
            )
        row = await cursor.fetchone()
        stats["last_uploaded"] = {"filename": row[0], "upload_time": row[1]} if row else None
        return stats


async def remove_media_by_path(filepath: str):
    """Remove a media record by its filepath."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM media WHERE filepath=?", (filepath,))
        await db.commit()


# ── LOG helpers ─────────────────────────────────────────────

async def add_log(message: str, level: str = "INFO"):
    """Insert a log entry."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO logs (level, message) VALUES (?, ?)",
            (level, message),
        )
        await db.commit()


async def get_logs(limit: int = 50) -> list[dict]:
    """Return the most recent log entries."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM logs ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
