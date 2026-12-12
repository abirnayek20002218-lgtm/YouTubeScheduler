"""
main.py — FastAPI application entry point for YouTubeScheduler.
Uses Playwright Browser Automation (YouTube Studio) — No API quota limits!
Supports multiple YouTube Channels with isolated browser profiles, live folder monitoring,
and configurable Unlisted / Public / Private upload privacy.
"""

import os
import json
import shutil
import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel

import database as db
from config import config, get_account_uploaded_folder, get_profiles_dir
from scheduler import (
    start_scheduler,
    pause_scheduler,
    resume_scheduler,
    stop_scheduler,
    get_scheduler_status,
    scan_account_folder,
)
from uploader import (
    connect_channel_via_browser,
    connect_channel_from_browser_profile,
    list_local_browser_profiles,
    update_video_privacy,
    is_internet_available,
)

_folder_watcher_task: asyncio.Task | None = None


async def _global_folder_watcher():
    """Continuously monitor all configured channel folders while the app is running."""
    while True:
        try:
            accounts = await db.get_accounts()
            for acc in accounts:
                if acc.get("video_folder"):
                    await scan_account_folder(acc["page_id"])
        except asyncio.CancelledError:
            break
        except Exception:
            pass
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run startup/shutdown tasks."""
    global _folder_watcher_task
    await db.init_db()
    await db.reset_uploading_to_pending()
    await db.add_log("YouTube Scheduler started (Unlimited Browser Automation Edition).")

    _folder_watcher_task = asyncio.create_task(_global_folder_watcher())
    _pic_refresher_task = asyncio.create_task(_live_profile_pic_refresher())

    # Auto-resume previously running scheduler loops
    try:
        accounts = await db.get_accounts()
        for acc in accounts:
            if acc.get("running"):
                asyncio.create_task(start_scheduler(acc["page_id"]))
    except Exception as e:
        await db.add_log(f"Failed to auto-resume active loops on startup: {e}", "WARNING")

    yield

    if _folder_watcher_task:
        _folder_watcher_task.cancel()
        try:
            await _folder_watcher_task
        except asyncio.CancelledError:
            pass
    if _pic_refresher_task:
        _pic_refresher_task.cancel()
        try:
            await _pic_refresher_task
        except asyncio.CancelledError:
            pass


async def _live_profile_pic_refresher():
    """Periodically sync channel profile pictures from YouTube Studio so changes appear live."""
    await asyncio.sleep(8)
    first_run = True
    while True:
        try:
            accounts = await db.get_accounts()
            for acc in accounts:
                # On first run, prioritize missing pics; afterwards refresh all every 10 min
                if not first_run or not acc.get("profile_pic_url"):
                    pic_url = await asyncio.to_thread(
                        uploader.fetch_channel_profile_pic, acc.get("session_data", "")
                    )
                    if pic_url and pic_url != acc.get("profile_pic_url"):
                        await db.update_account(acc["page_id"], {"profile_pic_url": pic_url})
        except Exception:
            pass
        first_run = False
        await asyncio.sleep(21600)
        except asyncio.CancelledError:
            pass

    try:
        accounts = await db.get_accounts()
        for acc in accounts:
            if acc.get("running"):
                await stop_scheduler(acc["page_id"], shutdown=True)
    except Exception:
        pass
    await db.add_log("YouTube Scheduler shut down.")


app = FastAPI(title="YouTubeScheduler API", lifespan=lifespan)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def root():
    """Serve the main dashboard HTML."""
    return FileResponse(str(STATIC_DIR / "index.html"))


# ══════════════════════════════════════════════════════════════════════════
#  Pydantic request models
# ══════════════════════════════════════════════════════════════════════════

class BrowserConnectRequest(BaseModel):
    label: str | None = ""


class BrowserImportRequest(BaseModel):
    browser: str  # "chrome" or "firefox"
    profile_name: str
    label: str | None = ""


class AccountSettingsRequest(BaseModel):
    video_folder: str | None = None
    uploaded_folder: str | None = None
    hashtags: str | None = None
    auto_hashtags: int | None = None
    min_delay_minutes: int | None = None
    max_delay_minutes: int | None = None
    after_upload_action: str | None = None
    scheduler_mode: str | None = None
    daily_target: int | None = None
    max_per_slot: int | None = None
    privacy_status: str | None = None
    category_id: str | None = None
    custom_title: str | None = None
    custom_description: str | None = None


class FolderRequest(BaseModel):
    folder_path: str


class GlobalSettingsRequest(BaseModel):
    headless_browser: bool = True


class PublishVideoRequest(BaseModel):
    privacy_status: str = "public"


# ══════════════════════════════════════════════════════════════════════════
#  YouTube Channel Account Routes
# ══════════════════════════════════════════════════════════════════════════

@app.get("/api/accounts")
async def api_list_accounts():
    """List all connected YouTube channels."""
    accounts = await db.get_accounts()
    for acc in accounts:
        acc["username"] = acc["page_id"]
        acc["password"] = "browser-session"
        if not acc.get("profile_pic_url"):
            acc["profile_pic_url"] = ""
    return {"accounts": accounts}


@app.get("/api/browser-profiles")
async def api_list_browser_profiles():
    """List local Chrome and Firefox profiles available for cookie/session import."""
    return await asyncio.to_thread(list_local_browser_profiles)


@app.post("/api/accounts/import-profile")
async def api_import_browser_profile(body: BrowserImportRequest):
    """Import YouTube session from a local Chrome or Firefox profile."""
    ok, result = await connect_channel_from_browser_profile(
        body.browser.strip().lower(), body.profile_name.strip(), (body.label or "").strip()
    )
    if not ok:
        await db.add_log(f"Browser profile import failed ({body.browser}/{body.profile_name}): {result}", "ERROR")
        return {"ok": False, "message": result}

    ch_id = result["channel_id"]
    ch_name = result["channel_name"]
    pic_url = result["profile_pic_url"]
    session_json = json.dumps({"profile_dir": result["profile_dir"]})

    existing = await db.get_account(ch_id)
    if existing:
        shutil.rmtree(result["profile_dir"], ignore_errors=True)
        return {
            "ok": False,
            "already_connected": True,
            "message": "This channel already connected. Please try another channel.",
        }

    await db.add_account(
        {
            "page_id": ch_id,
            "page_name": ch_name,
            "access_token": "browser_session",
            "profile_pic_url": pic_url,
            "session_data": session_json,
            "privacy_status": "unlisted",
        }
    )

    await db.add_log(f"YouTube Channel Imported ({body.browser}/{body.profile_name}): {ch_name} ({ch_id})")
    return {
        "ok": True,
        "page_id": ch_id,
        "message": f"Successfully imported YouTube Channel: {ch_name}!",
    }


@app.post("/api/accounts/connect-browser")
async def api_connect_browser(body: BrowserConnectRequest):
    """Open Chrome so user can log into YouTube Studio once and save persistent session."""
    label = (body.label or "").strip()
    ok, result = await connect_channel_via_browser(label)
    if not ok:
        await db.add_log(f"Browser login failed: {result}", "ERROR")
        return {"ok": False, "message": f"Failed to connect channel: {result}"}

    ch_id = result["channel_id"]
    ch_name = result["channel_name"]
    pic_url = result["profile_pic_url"]
    session_json = json.dumps({"profile_dir": result["profile_dir"]})

    existing = await db.get_account(ch_id)
    if existing:
        shutil.rmtree(result["profile_dir"], ignore_errors=True)
        return {
            "ok": False,
            "already_connected": True,
            "message": "This channel already connected. Please try another channel.",
        }

    await db.add_account(
        {
            "page_id": ch_id,
            "page_name": ch_name,
            "access_token": "browser_session",
            "profile_pic_url": pic_url,
            "session_data": session_json,
            "privacy_status": "unlisted",
        }
    )

    await db.add_log(f"YouTube Channel Connected (Browser Session): {ch_name} ({ch_id})")
    return {
        "ok": True,
        "page_id": ch_id,
        "message": f"Successfully connected YouTube Channel: {ch_name}!",
    }


@app.delete("/api/accounts/{page_id}")
async def api_delete_account(page_id: str):
    """Disconnect and delete a YouTube channel and its browser profile."""
    await stop_scheduler(page_id)
    await db.delete_account(page_id)
    profile_dir = os.path.join(get_profiles_dir(), page_id)
    if os.path.isdir(profile_dir):
        shutil.rmtree(profile_dir, ignore_errors=True)
    return {"ok": True, "message": f"Channel {page_id} disconnected and removed."}


@app.get("/api/accounts/{page_id}/profile-pic")
async def api_account_profile_pic(page_id: str):
    """Return channel profile picture."""
    acc = await db.get_account(page_id)
    if acc and acc.get("profile_pic_url"):
        return RedirectResponse(url=acc["profile_pic_url"])

    return RedirectResponse(url="/static/logo.png")


@app.post("/api/accounts/{page_id}/refresh-pic")
async def api_refresh_account_profile_pic(page_id: str):
    """Re-fetch the channel's YouTube Studio profile picture using its saved browser profile."""
    acc = await db.get_account(page_id)
    if not acc:
        raise HTTPException(404, "Channel not found.")
    pic_url = await asyncio.to_thread(uploader.fetch_channel_profile_pic, acc.get("session_data", ""))
    if not pic_url:
        raise HTTPException(400, "Could not fetch profile picture from YouTube Studio.")
    await db.update_account(page_id, {"profile_pic_url": pic_url})
    return {"status": "ok", "profile_pic_url": pic_url}


# ══════════════════════════════════════════════════════════════════════════
#  Settings Routes
# ══════════════════════════════════════════════════════════════════════════

@app.post("/api/accounts/{page_id}/settings")
async def api_save_account_settings(page_id: str, body: AccountSettingsRequest):
    """Save configuration settings for a specific YouTube Channel."""
    updates = {k: v for k, v in body.model_dump().items() if v is not None}

    if "min_delay_minutes" in updates and "max_delay_minutes" in updates:
        if updates["min_delay_minutes"] > updates["max_delay_minutes"]:
            raise HTTPException(400, "Min delay cannot exceed Max delay.")

    if "privacy_status" in updates:
        if updates["privacy_status"] not in ("unlisted", "public", "private"):
            raise HTTPException(400, "Invalid privacy_status. Must be unlisted, public, or private.")

    await db.update_account(page_id, updates)
    return {"ok": True, "message": "Settings saved."}


@app.get("/api/settings/global")
async def api_get_global_settings():
    """Retrieve global browser automation settings."""
    return {"headless_browser": config.headless_browser}


@app.post("/api/settings/global")
async def api_save_global_settings(body: GlobalSettingsRequest):
    """Save global browser automation settings."""
    success = config.save_global_settings(body.headless_browser)
    if success:
        mode_str = "Headless (Background)" if body.headless_browser else "Visible Window"
        await db.add_log(f"Browser upload mode updated to: {mode_str}")
        return {"ok": True, "message": f"Browser mode set to {mode_str}."}
    raise HTTPException(500, "Failed to save global settings.")


# ══════════════════════════════════════════════════════════════════════════
#  Folder & Video Queue Routes
# ══════════════════════════════════════════════════════════════════════════

@app.post("/api/accounts/{page_id}/folder")
async def api_set_account_folder(page_id: str, body: FolderRequest):
    """Set monitored video folder for a YouTube Channel and scan it."""
    folder = body.folder_path.strip()
    if not os.path.isdir(folder):
        raise HTTPException(400, f"Folder not found: {folder}")

    await db.update_account(page_id, {"video_folder": folder})
    added, skipped = await scan_account_folder(page_id)
    account = await db.get_account(page_id)
    name = account["page_name"] if account else page_id

    await db.add_log(f"[{name}] Folder set & scanned: {folder} — {added} new, {skipped} already queued.")
    return {
        "ok": True,
        "folder": folder,
        "added": added,
        "skipped": skipped,
        "message": f"Found {added} new video(s), {skipped} already in queue.",
    }


@app.get("/api/videos")
async def api_get_media(username: str = None):
    """Return all video queue records."""
    media_list = await db.get_all_media(username)
    for m in media_list:
        m["account_username"] = m["account_page_id"]
    return {"videos": media_list}


@app.post("/api/videos/{media_id}/publish")
async def api_publish_video(media_id: int, body: PublishVideoRequest):
    """Publish an uploaded (e.g. Unlisted) YouTube video to Public or Private."""
    async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
        _db.row_factory = __import__("aiosqlite").Row
        cur = await _db.execute("SELECT * FROM media WHERE id=?", (media_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Media record not found.")
        item = dict(row)

    yt_id = item.get("youtube_video_id")
    if not yt_id:
        raise HTTPException(400, "No YouTube Video ID recorded for this item.")

    ok, msg = await update_video_privacy(item["account_page_id"], yt_id, body.privacy_status)
    return {"ok": ok, "message": msg}


@app.delete("/api/videos/{media_id}")
async def api_delete_media(media_id: int):
    """Remove a video item from the queue."""
    async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
        await _db.execute("DELETE FROM media WHERE id=?", (media_id,))
        await _db.commit()
    return {"ok": True, "message": "Video removed from queue."}


@app.post("/api/videos/clear")
async def api_clear_queue(username: str = None):
    """Clear video queue."""
    async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
        if username:
            await _db.execute("DELETE FROM media WHERE account_page_id=?", (username,))
        else:
            await _db.execute("DELETE FROM media")
        await _db.commit()
    return {"ok": True, "message": "Queue cleared."}


@app.post("/api/videos/rescan")
async def api_rescan(username: str = None):
    """Re-scan configured monitored folders."""
    if username:
        account = await db.get_account(username)
        if not account or not account.get("video_folder"):
            raise HTTPException(400, "No folder configured.")
        return await api_set_account_folder(username, FolderRequest(folder_path=account["video_folder"]))
    else:
        accounts = await db.get_accounts()
        total_added = 0
        for acc in accounts:
            if acc.get("video_folder"):
                added, _ = await scan_account_folder(acc["page_id"])
                total_added += added
        return {"ok": True, "message": f"Rescanned all folders. Added {total_added} new video(s)."}


@app.post("/api/choose-folder")
async def api_choose_folder():
    """Open native directory picker."""
    def pick_folder():
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder_path = filedialog.askdirectory(
            title="Select Video Folder",
            initialdir=os.path.expanduser("~"),
        )
        root.destroy()
        return folder_path

    try:
        selected_path = await asyncio.to_thread(pick_folder)
        if selected_path:
            normalized_path = os.path.normpath(selected_path).replace("\\", "/")
            return {"ok": True, "path": normalized_path}
        return {"ok": False, "message": "Selection cancelled."}
    except Exception as e:
        return {"ok": False, "error": str(e), "message": "Failed to open folder picker."}


# ══════════════════════════════════════════════════════════════════════════
#  Dashboard Stats & Schedulers
# ══════════════════════════════════════════════════════════════════════════

@app.get("/api/dashboard")
async def api_dashboard(username: str = None):
    """Return dashboard statistics."""
    stats = await db.get_dashboard_stats(username)

    scheduler_status = {
        "running": False,
        "paused": False,
        "status_message": "Stopped",
        "next_upload_time": None,
    }

    if username:
        scheduler_status = get_scheduler_status(username)
    else:
        accounts = await db.get_accounts()
        for acc in accounts:
            status = get_scheduler_status(acc["page_id"])
            if status.get("running"):
                scheduler_status = status
                break

    video_folder = ""
    uploaded_folder = ""
    after_upload = "move"
    hashtags = ""
    auto_hashtags = 0
    min_delay = 0
    max_delay = 1
    scheduler_mode = "interval"
    daily_target = 10
    max_per_slot = 2
    privacy_status = "unlisted"

    if username:
        acc = await db.get_account(username)
        if acc:
            video_folder = acc.get("video_folder", "")
            uploaded_folder = get_account_uploaded_folder(video_folder, acc.get("uploaded_folder", ""))
            after_upload = acc.get("after_upload_action", "move")
            hashtags = acc.get("hashtags", "")
            auto_hashtags = acc.get("auto_hashtags", 0)
            min_delay = acc.get("min_delay_minutes", 0)
            max_delay = acc.get("max_delay_minutes", 1)
            scheduler_mode = acc.get("scheduler_mode", "interval")
            daily_target = acc.get("daily_target", 10)
            max_per_slot = acc.get("max_per_slot", 2)
            privacy_status = acc.get("privacy_status", "unlisted")

    online = await asyncio.to_thread(is_internet_available, 2.0)

    return {
        "stats": stats,
        "scheduler": scheduler_status,
        "internet_online": online,
        "settings": {
            "video_folder": video_folder,
            "uploaded_folder": uploaded_folder,
            "after_upload": after_upload,
            "hashtags": hashtags,
            "auto_hashtags": auto_hashtags,
            "min_delay": min_delay,
            "max_delay": max_delay,
            "scheduler_mode": scheduler_mode,
            "daily_target": daily_target,
            "max_per_slot": max_per_slot,
            "privacy_status": privacy_status,
            "account": username or "Overview",
            "proxies_count": len(config.proxies),
            "current_proxy": config.get_current_proxy(),
        },
    }


@app.post("/api/proxies/reload")
async def api_reload_proxies():
    """Reload proxies from proxies.txt at runtime."""
    config._load_proxies()
    msg = f"Reloaded proxies.txt. Loaded {len(config.proxies)} proxy/proxies."
    await db.add_log(msg)
    return {"ok": True, "proxies_count": len(config.proxies), "message": msg}


@app.post("/api/accounts/{page_id}/scheduler/{action}")
async def api_account_scheduler_action(page_id: str, action: str):
    """Manage background loop state."""
    if action == "start":
        return await start_scheduler(page_id)
    elif action == "pause":
        return await pause_scheduler(page_id)
    elif action == "resume":
        return await resume_scheduler(page_id)
    elif action == "stop":
        return await stop_scheduler(page_id)
    raise HTTPException(400, f"Invalid action: {action}")


# ══════════════════════════════════════════════════════════════════════════
#  Logs Routes
# ══════════════════════════════════════════════════════════════════════════

@app.get("/api/logs")
async def api_logs(limit: int = 50):
    """Return the most recent log entries."""
    logs = await db.get_logs(limit)
    return {"logs": logs}


@app.delete("/api/logs")
async def api_clear_logs():
    """Clear all log entries."""
    async with __import__("aiosqlite").connect(db.DB_PATH) as _db:
        await _db.execute("DELETE FROM logs")
        await _db.commit()
    return {"ok": True, "message": "Logs cleared."}


# ══════════════════════════════════════════════════════════════════════════
#  Auto-Update Routes (GitHub Releases)
# ══════════════════════════════════════════════════════════════════════════

@app.get("/api/update/check")
async def api_check_update():
    """Check GitHub Releases for a newer version."""
    from app_updater import check_for_update
    return await asyncio.to_thread(check_for_update)


class ApplyUpdateRequest(BaseModel):
    download_url: str


@app.post("/api/update/apply")
async def api_apply_update(body: ApplyUpdateRequest):
    """Download and apply the latest EXE update, then restart."""
    from app_updater import download_and_apply_update
    ok, msg = await asyncio.to_thread(download_and_apply_update, body.download_url)
    if ok:
        async def _exit_soon():
            await asyncio.sleep(1.0)
            os._exit(0)
        asyncio.create_task(_exit_soon())
    return {"ok": ok, "message": msg}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False, log_level="info")
