"""
scheduler.py — Background upload scheduler & live folder monitor for YouTubeScheduler.
Supports running concurrent upload loops for multiple YouTube Channels.
"""

import os
import asyncio
import random
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import database as db
from uploader import upload_media, is_internet_available
from caption_gen import generate_caption, get_proxy_geo_data, extract_video_metadata

VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv", ".flv", ".webm"}


class AccountScheduler:
    """State container for a YouTube Channel's background scheduler."""

    def __init__(self, page_id: str):
        self.page_id = page_id
        self.running = False
        self.paused = False
        self.stop_event = asyncio.Event()
        self.resume_event = asyncio.Event()
        self.resume_event.set()

        self.next_upload_time: datetime | None = None
        self.current_task: asyncio.Task | None = None
        self.status_message: str = "Idle"


# Global schedulers dictionary — keyed by YouTube Channel ID (page_id)
schedulers: dict[str, AccountScheduler] = {}


async def scan_account_folder(page_id: str) -> tuple[int, int]:
    """Scan a channel's video_folder for new video files and add them to the queue."""
    account = await db.get_account(page_id)
    if not account:
        return 0, 0
    folder = (account.get("video_folder") or "").strip()
    if not folder or not os.path.isdir(folder):
        return 0, 0

    hashtags = account.get("hashtags", "#shorts #youtube #viral")
    auto_hashtags = bool(account.get("auto_hashtags", 0))

    added = 0
    skipped = 0
    try:
        entries = list(os.scandir(folder))
    except Exception:
        return 0, 0

    for entry in entries:
        if not entry.is_file():
            continue
        ext = Path(entry.name).suffix.lower()
        if ext not in VIDEO_EXTENSIONS:
            continue
        try:
            if entry.stat().st_size == 0:
                continue
        except Exception:
            continue

        emb_meta = await asyncio.to_thread(extract_video_metadata, entry.path)
        caption = await asyncio.to_thread(generate_caption, entry.name, hashtags, auto_hashtags, entry.path)
        row_id = await db.add_media(entry.name, entry.path, page_id, caption)
        if row_id:
            added += 1
            if emb_meta.get("title"):
                await db.add_log(
                    f"[@{account['page_name']}] Detected embedded SEO metadata for {entry.name}: {emb_meta['title'][:70]}"
                )
        else:
            skipped += 1

    if added > 0:
        await db.add_log(
            f"[@{account['page_name']}] Folder monitor detected {added} new video(s) in {folder}."
        )
    return added, skipped


# ── Public control API ───────────────────────────────────────────

async def start_scheduler(page_id: str):
    """Start the background upload & folder-monitoring loop for a YouTube Channel."""
    if page_id not in schedulers:
        schedulers[page_id] = AccountScheduler(page_id)

    state = schedulers[page_id]
    if state.running:
        return {"ok": False, "message": f"Scheduler is already running for Channel ID: {page_id}."}

    state.stop_event.clear()
    state.resume_event.set()
    state.running = True
    state.paused = False
    state.status_message = "Monitoring & Running"

    state.current_task = asyncio.create_task(_scheduler_loop(page_id))

    await db.update_account(
        page_id,
        {"running": 1, "paused": 0, "status_message": "Monitoring & Running"},
    )

    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id
    await db.add_log(f"Scheduler started for YouTube Channel: {name}.")
    return {"ok": True, "message": f"Scheduler started for {name}."}


async def pause_scheduler(page_id: str):
    """Pause the scheduler for a specific YouTube Channel."""
    if page_id not in schedulers:
        return {"ok": False, "message": f"Scheduler is not running for Channel ID: {page_id}."}

    state = schedulers[page_id]
    if not state.running or state.paused:
        return {"ok": False, "message": "Scheduler is not running or already paused."}

    state.paused = True
    state.resume_event.clear()
    state.status_message = "Paused"

    await db.update_account(page_id, {"paused": 1, "status_message": "Paused"})

    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id
    await db.add_log(f"Scheduler paused for YouTube Channel: {name}.")
    return {"ok": True, "message": f"Scheduler paused for {name}."}


async def resume_scheduler(page_id: str):
    """Resume a paused scheduler for a YouTube Channel."""
    if page_id not in schedulers:
        return {"ok": False, "message": f"Scheduler is not initialized for Channel ID: {page_id}."}

    state = schedulers[page_id]
    if not state.paused:
        return {"ok": False, "message": "Scheduler is not paused."}

    state.paused = False
    state.resume_event.set()
    state.status_message = "Monitoring & Running"

    await db.update_account(
        page_id, {"paused": 0, "status_message": "Monitoring & Running"}
    )

    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id
    await db.add_log(f"Scheduler resumed for YouTube Channel: {name}.")
    return {"ok": True, "message": f"Scheduler resumed for {name}."}


async def stop_scheduler(page_id: str, shutdown: bool = False):
    """Stop the scheduler loop entirely."""
    if page_id not in schedulers:
        return {"ok": False, "message": f"Scheduler is not running for Channel ID: {page_id}."}

    state = schedulers[page_id]
    if not state.running:
        return {"ok": False, "message": "Scheduler is not running."}

    state.stop_event.set()
    state.resume_event.set()

    if state.current_task:
        state.current_task.cancel()
        try:
            await state.current_task
        except asyncio.CancelledError:
            pass

    state.running = False
    state.paused = False
    state.next_upload_time = None
    state.current_task = None
    state.status_message = "Stopped"

    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id
    if not shutdown:
        await db.update_account(
            page_id,
            {
                "running": 0,
                "paused": 0,
                "status_message": "Stopped",
                "next_upload_time": "",
            },
        )
        await db.add_log(f"Scheduler stopped for YouTube Channel: {name}.")
    else:
        await db.update_account(page_id, {"status_message": "Offline (Suspended)"})
        await db.add_log(f"Scheduler suspended for YouTube Channel: {name} due to shutdown.")
    return {"ok": True, "message": f"Scheduler stopped for {name}."}


def get_scheduler_status(page_id: str) -> dict:
    """Return current scheduler state."""
    if page_id in schedulers:
        state = schedulers[page_id]
        return {
            "running": state.running,
            "paused": state.paused,
            "status_message": state.status_message,
            "next_upload_time": state.next_upload_time.isoformat() if state.next_upload_time else None,
        }
    return {
        "running": False,
        "paused": False,
        "status_message": "Stopped",
        "next_upload_time": None,
    }


async def count_uploads_in_slot(page_id: str, start_dt: datetime, end_dt: datetime) -> int:
    """Count number of uploaded videos in the given timezone datetime range."""
    start_utc = start_dt.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "")
    end_utc = end_dt.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "")

    async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
        cursor = await _db.execute(
            "SELECT COUNT(*) FROM media WHERE account_page_id = ? AND status = 'uploaded' AND upload_time >= ? AND upload_time < ?",
            (page_id, start_utc, end_utc),
        )
        row = await cursor.fetchone()
        return row[0] if row else 0


def get_next_slot_start(current_dt: datetime, current_slot_idx: int) -> datetime:
    if current_slot_idx == 0:
        return current_dt.replace(hour=12, minute=0, second=0, microsecond=0)
    elif current_slot_idx == 1:
        return current_dt.replace(hour=18, minute=0, second=0, microsecond=0)
    else:
        next_day = current_dt + timedelta(days=1)
        return next_day.replace(hour=8, minute=0, second=0, microsecond=0)


def get_first_slot_start_after(current_dt: datetime) -> datetime:
    h = current_dt.hour
    if h < 8:
        return current_dt.replace(hour=8, minute=0, second=0, microsecond=0)
    elif h < 12:
        return current_dt.replace(hour=12, minute=0, second=0, microsecond=0)
    elif h < 18:
        return current_dt.replace(hour=18, minute=0, second=0, microsecond=0)
    else:
        next_day = current_dt + timedelta(days=1)
        return next_day.replace(hour=8, minute=0, second=0, microsecond=0)


async def get_next_smart_upload_time(
    page_id: str, timezone_str: str, daily_target: int, max_per_slot: int
) -> datetime:
    """Calculate the next upload time in local timezone and return it in system timezone."""
    PEAK_SLOTS = [(8, 10), (12, 14), (18, 22)]
    daily_target = max(1, daily_target)
    interval_minutes = max(5, int(480 / daily_target))

    tz = ZoneInfo(timezone_str)
    now_tz = datetime.now(tz)
    candidate_tz = now_tz + timedelta(minutes=interval_minutes)

    for _ in range(24):
        h = candidate_tz.hour
        slot_index = -1
        for idx, (start_h, end_h) in enumerate(PEAK_SLOTS):
            if start_h <= h < end_h:
                slot_index = idx
                break

        if slot_index == -1:
            candidate_tz = get_first_slot_start_after(candidate_tz)
            continue

        start_h, end_h = PEAK_SLOTS[slot_index]
        slot_start_dt = candidate_tz.replace(hour=start_h, minute=0, second=0, microsecond=0)
        slot_end_dt = candidate_tz.replace(hour=end_h, minute=0, second=0, microsecond=0)

        uploaded_count = await count_uploads_in_slot(page_id, slot_start_dt, slot_end_dt)
        if uploaded_count >= max_per_slot:
            candidate_tz = get_next_slot_start(candidate_tz, slot_index)
            continue
        break

    local_tz = datetime.now().astimezone().tzinfo
    candidate_local = candidate_tz.astimezone(local_tz)
    return candidate_local.replace(tzinfo=None)


# ── Internal loop ──────────────────────────────────────────────────────────

async def _scheduler_loop(page_id: str):
    """Main background folder-monitoring & upload loop for a YouTube Channel."""
    state = schedulers[page_id]
    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id
    await db.add_log(f"Scheduler loop started for YouTube Channel: {name}.")

    # Restore future next_upload_time if any
    try:
        next_time_str = account.get("next_upload_time") if account else None
        if next_time_str:
            next_time = datetime.fromisoformat(next_time_str)
            now = datetime.now()
            if next_time > now:
                remaining_seconds = (next_time - now).total_seconds()
                delay_minutes = remaining_seconds / 60
                state.next_upload_time = next_time
                state.status_message = f"Waiting {delay_minutes:.1f} min until next upload (restored)"
                await db.update_account(
                    page_id,
                    {
                        "status_message": state.status_message,
                        "next_upload_time": state.next_upload_time.isoformat(),
                    },
                )
                elapsed = 0.0
                chunk = 5.0
                while elapsed < remaining_seconds and not state.stop_event.is_set():
                    await state.resume_event.wait()
                    if state.stop_event.is_set():
                        break
                    await asyncio.sleep(min(chunk, remaining_seconds - elapsed))
                    elapsed += chunk
    except Exception as e:
        await db.add_log(f"[{name}] Failed to restore next upload time: {e}", "WARNING")

    while not state.stop_event.is_set():
        await state.resume_event.wait()
        if state.stop_event.is_set():
            break

        # Check internet connectivity before attempting any upload
        online = await asyncio.to_thread(is_internet_available)
        if not online:
            offline_msg = "Offline — Waiting for internet connection"
            if state.status_message != offline_msg:
                await db.add_log(f"[{name}] No internet connection. Frozen in Offline mode.", "WARNING")
            state.status_message = offline_msg
            await db.update_account(page_id, {"status_message": offline_msg})
            try:
                await asyncio.wait_for(asyncio.shield(state.stop_event.wait()), timeout=10)
            except asyncio.TimeoutError:
                pass
            continue

        # Continuously monitor the channel's folder for newly added videos
        await scan_account_folder(page_id)

        media_item = await db.get_next_pending(page_id)

        if media_item is None:
            acc_info = await db.get_account(page_id)
            async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
                cur = await _db.execute(
                    "SELECT COUNT(*), MAX(error_msg) FROM media WHERE account_page_id=? AND status='failed' AND retry_count >= 3",
                    (page_id,),
                )
                f_row = await cur.fetchone()
            failed_cnt = f_row[0] if f_row else 0
            last_err = (f_row[1] or "Unknown error") if f_row else ""

            if failed_cnt > 0:
                empty_msg = f"{failed_cnt} video(s) failed: {last_err[:80]}"
            else:
                empty_msg = "Boss, you have no video yet now"

            if state.status_message != empty_msg:
                await db.add_log(f"[{name}] {empty_msg}", "WARNING")
            state.status_message = empty_msg
            await db.update_account(
                page_id,
                {"status_message": empty_msg, "next_upload_time": ""},
            )
            try:
                await asyncio.wait_for(asyncio.shield(state.stop_event.wait()), timeout=10)
            except asyncio.TimeoutError:
                pass
            continue

        account = await db.get_account(page_id)
        if not account:
            break

        hashtags = account.get("hashtags", "#shorts #youtube #viral")
        auto_hashtags = bool(account.get("auto_hashtags", 0))

        if not media_item.get("caption") or auto_hashtags:
            caption = await asyncio.to_thread(
                generate_caption, media_item["filename"], hashtags, auto_hashtags, media_item["filepath"]
            )
            async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
                await _db.execute(
                    "UPDATE media SET caption=? WHERE id=?",
                    (caption, media_item["id"]),
                )
                await _db.commit()
            media_item["caption"] = caption

        state.status_message = f"Uploading: {media_item['filename']}"
        state.next_upload_time = None
        await db.update_account(
            page_id,
            {"status_message": state.status_message, "next_upload_time": ""},
        )

        success, message = await upload_media(media_item)

        if message == "OFFLINE":
            state.status_message = "Offline — Waiting for internet connection"
            await db.update_account(page_id, {"status_message": state.status_message})
            try:
                await asyncio.wait_for(asyncio.shield(state.stop_event.wait()), timeout=10)
            except asyncio.TimeoutError:
                pass
            continue

        if success:
            await db.add_log(
                f"Upload complete: {media_item['filename']} for YouTube Channel {account['page_name']}"
            )
        else:
            await db.add_log(
                f"Upload issue ({media_item['filename']}) for {account['page_name']}: {message}",
                "WARNING",
            )

        if state.stop_event.is_set():
            break

        scheduler_mode = account.get("scheduler_mode", "interval")
        if scheduler_mode == "smart":
            from config import config
            proxy = config.get_current_proxy()
            geo_data = get_proxy_geo_data(proxy)
            timezone_str = geo_data.get("timezone", "UTC")
            daily_target = account.get("daily_target", 10)
            max_per_slot = account.get("max_per_slot", 2)

            state.next_upload_time = await get_next_smart_upload_time(
                page_id, timezone_str, daily_target, max_per_slot
            )
            now = datetime.now()
            delay_seconds = max(1.0, (state.next_upload_time - now).total_seconds())
            delay_minutes = delay_seconds / 60
            state.status_message = f"Smart Mode: waiting {delay_minutes:.1f} min"
        else:
            min_delay = int(account.get("min_delay_minutes", 0))
            max_delay = int(account.get("max_delay_minutes", 1))
            if max_delay <= 0 and min_delay <= 0:
                delay_minutes = 0.0
                delay_seconds = 2.0
                state.next_upload_time = None
                state.status_message = "Monitoring & Running (Immediate)"
            else:
                delay_minutes = random.uniform(min_delay, max_delay)
                delay_seconds = delay_minutes * 60
                state.next_upload_time = datetime.now() + timedelta(seconds=delay_seconds)
                state.status_message = f"Waiting {delay_minutes:.1f} min until next upload"

        await db.update_account(
            page_id,
            {
                "status_message": state.status_message,
                "next_upload_time": state.next_upload_time.isoformat()
                if state.next_upload_time
                else "",
            },
        )

        if delay_seconds > 5:
            await db.add_log(
                f"[{account['page_name']}] Next upload in {delay_minutes:.1f} minutes "
                f"({state.next_upload_time.strftime('%H:%M:%S')}) [{scheduler_mode.upper()} mode]"
            )

        elapsed = 0.0
        chunk = 5.0
        while elapsed < delay_seconds and not state.stop_event.is_set():
            await state.resume_event.wait()
            if state.stop_event.is_set():
                break
            await asyncio.sleep(min(chunk, delay_seconds - elapsed))
            elapsed += chunk

    state.running = False
    state.paused = False
    state.next_upload_time = None
    state.status_message = "Stopped"

    await db.update_account(
        page_id,
        {
            "running": 0,
            "paused": 0,
            "status_message": "Stopped",
            "next_upload_time": "",
        },
    )
    await db.add_log(f"Scheduler loop exited for Channel {name}.")
