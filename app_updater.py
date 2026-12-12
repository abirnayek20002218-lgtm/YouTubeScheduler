"""
app_updater.py — GitHub Releases Auto-Updater for YouTubeScheduler.
Checks https://api.github.com/repos/abirnayek20002218-lgtm/YouTubeScheduler/releases/latest
and safely replaces the running EXE while preserving ytscheduler.db and profiles/.
"""

import os
import sys
import subprocess
import requests
from database import get_base_dir
from config import APP_VERSION, GITHUB_REPO


def _parse_version(v: str) -> tuple[int, ...]:
    v = (v or "0").strip().lstrip("vV")
    parts = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_for_update() -> dict:
    """Check GitHub Releases for a newer version of YouTubeScheduler.exe."""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        res = requests.get(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "YouTubeScheduler"},
            timeout=8,
        )
        if res.status_code == 404:
            return {
                "ok": True,
                "available": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "message": "No releases published yet.",
            }
        if res.status_code != 200:
            return {
                "ok": False,
                "available": False,
                "current_version": APP_VERSION,
                "message": f"GitHub API returned {res.status_code}",
            }

        data = res.json()
        latest_tag = data.get("tag_name", APP_VERSION)
        notes = data.get("body", "") or ""
        assets = data.get("assets", []) or []

        exe_url = ""
        for a in assets:
            name = (a.get("name") or "").lower()
            if name == "youtubescheduler.exe" or name.endswith(".exe"):
                exe_url = a.get("browser_download_url", "")
                break

        is_newer = _parse_version(latest_tag) > _parse_version(APP_VERSION) and bool(exe_url)
        return {
            "ok": True,
            "available": is_newer,
            "current_version": APP_VERSION,
            "latest_version": latest_tag.lstrip("vV"),
            "download_url": exe_url,
            "release_notes": notes[:500],
            "message": f"Update v{latest_tag.lstrip('vV')} available!" if is_newer else "You are on the latest version.",
        }
    except Exception as e:
        return {
            "ok": False,
            "available": False,
            "current_version": APP_VERSION,
            "message": f"Update check failed: {e}",
        }


def download_and_apply_update(download_url: str) -> tuple[bool, str]:
    """Download new EXE next to the current EXE and swap via a detached batch script."""
    if not getattr(sys, "frozen", False):
        return False, "Auto-update only runs in the packaged .exe version."

    if not download_url:
        return False, "Missing download URL."

    base_dir = get_base_dir()
    current_exe = sys.executable
    exe_name = os.path.basename(current_exe)
    new_exe = os.path.join(base_dir, "YouTubeScheduler_new.exe")
    bat_path = os.path.join(base_dir, "_apply_update.bat")

    try:
        with requests.get(download_url, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(new_exe, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        f.write(chunk)

        if os.path.getsize(new_exe) < 1_000_000:
            os.remove(new_exe)
            return False, "Downloaded file seems incomplete."

        bat_content = f"""@echo off
timeout /t 2 /nobreak >nul
taskkill /F /IM "{exe_name}" >nul 2>&1
timeout /t 1 /nobreak >nul
move /Y "{new_exe}" "{current_exe}"
start "" "{current_exe}"
del "%~f0"
"""
        with open(bat_path, "w", encoding="utf-8") as bf:
            bf.write(bat_content)

        CREATE_NO_WINDOW = 0x08000000
        subprocess.Popen(
            ["cmd", "/c", bat_path],
            cwd=base_dir,
            creationflags=CREATE_NO_WINDOW,
            close_fds=True,
        )
        return True, "Update downloaded! Restarting application..."
    except Exception as e:
        return False, f"Update failed: {e}"
