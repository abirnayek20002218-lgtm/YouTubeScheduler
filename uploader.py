"""
uploader.py — YouTube Studio Browser Automation Uploader (No API / No 6-video quota limit).
Uses Playwright with persistent Chrome/Edge profiles per channel so each channel
stays logged in and can upload unlimited videos as Unlisted, Public, or Private.
"""

import os
import re
import time
import json
import shutil
import asyncio
import threading

import database as db
from config import config, get_account_uploaded_folder, get_profiles_dir
from caption_gen import parse_youtube_metadata

STUDIO_URL = "https://studio.youtube.com"
_nodejs_lock = threading.Lock()


def is_internet_available(timeout: float = 3.0) -> bool:
    """Quickly check if internet / DNS / YouTube Studio is reachable."""
    import socket
    for host, port in (("studio.youtube.com", 443), ("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except Exception:
            continue
    return False


def _ensure_playwright_nodejs():
    """Ensure PLAYWRIGHT_NODEJS_PATH and driver package persist outside %TEMP%\\_MEI* (prevents 3-day temp cleanup crash)."""
    import sys
    import playwright
    from playwright._impl import _driver as pw_driver

    with _nodejs_lock:
        base_dir = db.get_base_dir()
        persistent_node = os.path.join(base_dir, "playwright_node.exe")
        persistent_pkg = os.path.join(base_dir, "playwright_driver_pkg")
        persistent_cli = os.path.join(persistent_pkg, "cli.js")

        # 1. Persist node.exe
        if not os.path.exists(persistent_node):
            candidates = [
                os.path.join(os.path.dirname(playwright.__file__), "driver", "node.exe"),
                os.path.join(getattr(sys, "_MEIPASS", ""), "playwright", "driver", "node.exe"),
                r"C:\Program Files\nodejs\node.exe",
                shutil.which("node") or "",
            ]
            for cand in candidates:
                if cand and os.path.exists(cand):
                    tmp_node = persistent_node + ".tmp"
                    try:
                        shutil.copy2(cand, tmp_node)
                        os.replace(tmp_node, persistent_node)
                    except Exception:
                        persistent_node = cand
                    break

        if os.path.exists(persistent_node):
            os.environ["PLAYWRIGHT_NODEJS_PATH"] = persistent_node

        # 2. Persist driver/package directory (cli.js & dependencies) so %TEMP% cleanup never breaks driver
        if not os.path.exists(persistent_cli):
            pkg_candidates = [
                os.path.join(os.path.dirname(playwright.__file__), "driver", "package"),
                os.path.join(getattr(sys, "_MEIPASS", ""), "playwright", "driver", "package"),
            ]
            for src_pkg in pkg_candidates:
                if src_pkg and os.path.isdir(src_pkg) and os.path.exists(os.path.join(src_pkg, "cli.js")):
                    tmp_pkg = persistent_pkg + "_tmp"
                    try:
                        if os.path.exists(tmp_pkg):
                            shutil.rmtree(tmp_pkg, ignore_errors=True)
                        shutil.copytree(src_pkg, tmp_pkg)
                        if os.path.exists(persistent_pkg):
                            shutil.rmtree(persistent_pkg, ignore_errors=True)
                        os.replace(tmp_pkg, persistent_pkg)
                    except Exception:
                        pass
                    break

        # 3. Patch compute_driver_executable so Playwright always uses persistent node + cli.js
        if os.path.exists(persistent_node) and os.path.exists(persistent_cli):
            pw_driver.compute_driver_executable = lambda: (persistent_node, persistent_cli)


def _launch_persistent_context(pw, profile_dir: str, headless: bool, proxy: str | None = None):
    """Launch a persistent Chromium/Chrome/Edge browser context with anti-detection flags."""
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    kwargs = {
        "user_data_dir": profile_dir,
        "headless": headless,
        "args": launch_args,
        "viewport": {"width": 1280, "height": 840},
        "ignore_default_args": ["--enable-automation"],
    }
    if proxy:
        kwargs["proxy"] = {"server": proxy}

    # Prefer real Google Chrome -> Microsoft Edge -> Playwright Chromium
    for channel in ("chrome", "msedge", None):
        try:
            if channel:
                return pw.chromium.launch_persistent_context(channel=channel, **kwargs)
            return pw.chromium.launch_persistent_context(**kwargs)
        except Exception:
            continue

    raise RuntimeError(
        "Could not launch Chrome, Edge, or Chromium. Please install Google Chrome or run 'playwright install chromium'."
    )


def _interactive_browser_login(temp_profile_dir: str, custom_label: str = "") -> dict:
    """
    Open a visible Chrome window to YouTube Studio so the user can log into their Google account.
    Waits until YouTube Studio loads (/channel/UC...) and returns channel metadata.
    """
    _ensure_playwright_nodejs()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        context = _launch_persistent_context(
            pw, temp_profile_dir, headless=False, proxy=config.get_current_proxy()
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(STUDIO_URL, wait_until="domcontentloaded")

        channel_id = ""
        channel_name = custom_label.strip() or "YouTube Channel"
        profile_pic = ""

        # Wait up to 5 minutes for user to finish Google Login and land on YouTube Studio
        deadline = time.time() + 300
        while time.time() < deadline:
            try:
                pages = list(context.pages)
                if not pages:
                    break
            except Exception:
                break

            matched_page = None
            for p in pages:
                try:
                    u = p.url
                except Exception:
                    continue
                m = re.search(r"studio\.youtube\.com/channel/(UC[\w-]+)", u)
                if m:
                    channel_id = m.group(1)
                    matched_page = p
                    break

            if channel_id and matched_page:
                try:
                    matched_page.wait_for_timeout(2500)
                except Exception:
                    time.sleep(2.5)
                try:
                    name_el = matched_page.locator("#channel-name, ytcp-entity-page #entity-name").first
                    if name_el.count() > 0:
                        txt = name_el.inner_text(timeout=2000).strip()
                        if txt:
                            channel_name = custom_label.strip() or txt
                except Exception:
                    pass

                try:
                    img_el = matched_page.locator("#avatar-btn img, ytcp-img-with-fallback#avatar img").first
                    if img_el.count() > 0:
                        src = img_el.get_attribute("src", timeout=2000)
                        if src:
                            profile_pic = src
                except Exception:
                    pass
                break

            try:
                pages[0].wait_for_timeout(1000)
            except Exception:
                break

        try:
            context.close()
        except Exception:
            pass
        time.sleep(1.5)

        if not channel_id:
            raise RuntimeError("Login cancelled or timed out before YouTube Studio loaded.")

        return {
            "channel_id": channel_id,
            "channel_name": channel_name,
            "profile_pic_url": profile_pic,
        }


def list_local_browser_profiles() -> dict:
    """Discover available local Chrome and Firefox profiles, ordering last-used first."""
    chrome_profiles = []
    last_used_chrome = ""
    chrome_ud = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")
    if os.path.isdir(chrome_ud):
        local_state_path = os.path.join(chrome_ud, "Local State")
        if os.path.exists(local_state_path):
            try:
                with open(local_state_path, "r", encoding="utf-8") as f:
                    ls = json.load(f)
                    last_used_chrome = ls.get("profile", {}).get("last_used", "")
            except Exception:
                pass
        for name in sorted(os.listdir(chrome_ud)):
            if name == "Default" or name.startswith("Profile "):
                if os.path.isdir(os.path.join(chrome_ud, name)):
                    chrome_profiles.append(name)
        if last_used_chrome and last_used_chrome in chrome_profiles:
            chrome_profiles.remove(last_used_chrome)
            chrome_profiles.insert(0, last_used_chrome)

    firefox_profiles = []
    ff_dir = os.path.expandvars(r"%APPDATA%\Mozilla\Firefox\Profiles")
    if os.path.isdir(ff_dir):
        ff_with_mtime = []
        for name in os.listdir(ff_dir):
            ck = os.path.join(ff_dir, name, "cookies.sqlite")
            if os.path.exists(ck):
                ff_with_mtime.append((os.path.getmtime(ck), name))
        ff_with_mtime.sort(reverse=True)
        firefox_profiles = [name for _, name in ff_with_mtime]

    return {
        "chrome": chrome_profiles,
        "firefox": firefox_profiles,
        "last_used_chrome": last_used_chrome,
    }


def _import_chrome_profile_sync(profile_name: str, temp_ud: str, custom_label: str = "") -> dict:
    """Copy a local Chrome profile (requires Chrome to be closed) and verify YouTube Studio."""
    from playwright.sync_api import sync_playwright

    src_ud = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")
    src_prof = os.path.join(src_ud, profile_name)
    if not os.path.isdir(src_prof):
        raise RuntimeError(f"Chrome profile '{profile_name}' not found.")

    dst_prof = os.path.join(temp_ud, "Default")
    os.makedirs(os.path.join(dst_prof, "Network"), exist_ok=True)

    local_state = os.path.join(src_ud, "Local State")
    if os.path.exists(local_state):
        shutil.copy2(local_state, os.path.join(temp_ud, "Local State"))

    for rel in [r"Network\Cookies", "Preferences", "Web Data", "Login Data"]:
        sp = os.path.join(src_prof, rel)
        if os.path.exists(sp):
            try:
                shutil.copy2(sp, os.path.join(dst_prof, rel))
            except PermissionError:
                raise RuntimeError(
                    "Chrome is currently running and locking its profile files. Please close Chrome completely and try again."
                )

    with sync_playwright() as pw:
        ctx = _launch_persistent_context(pw, temp_ud, headless=True, proxy=config.get_current_proxy())
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(STUDIO_URL, wait_until="domcontentloaded", timeout=45000)
            time.sleep(5)

            match = re.search(r"studio\.youtube\.com/channel/(UC[\w-]+)", page.url)
            if not match:
                raise RuntimeError(
                    f"Chrome profile '{profile_name}' is not logged into an active YouTube Studio channel (URL: {page.url})."
                )

            channel_id = match.group(1)
            channel_name = custom_label.strip() or f"YouTube ({profile_name})"
            profile_pic = ""
            try:
                name_el = page.locator("#channel-name, ytcp-entity-page #entity-name").first
                if name_el.count() > 0:
                    txt = name_el.inner_text(timeout=3000).strip()
                    if txt:
                        channel_name = custom_label.strip() or txt
            except Exception:
                pass
            try:
                img_el = page.locator("#avatar-btn img, ytcp-img-with-fallback#avatar img").first
                if img_el.count() > 0:
                    src = img_el.get_attribute("src", timeout=2000)
                    if src:
                        profile_pic = src
            except Exception:
                pass

            return {
                "channel_id": channel_id,
                "channel_name": channel_name,
                "profile_pic_url": profile_pic,
            }
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def _import_firefox_cookies_sync(profile_name: str, temp_ud: str, custom_label: str = "") -> dict:
    """Import YouTube/Google cookies from a local Firefox profile into a persistent Playwright profile."""
    import sqlite3
    import tempfile
    from playwright.sync_api import sync_playwright

    ff_db = os.path.expandvars(rf"%APPDATA%\Mozilla\Firefox\Profiles\{profile_name}\cookies.sqlite")
    if not os.path.exists(ff_db):
        raise RuntimeError(f"Firefox profile '{profile_name}' cookies.sqlite not found.")

    tmp = os.path.join(tempfile.gettempdir(), f"ff_imp_{int(time.time())}.sqlite")
    shutil.copy2(ff_db, tmp)
    for ext in ("-wal", "-shm"):
        if os.path.exists(ff_db + ext):
            shutil.copy2(ff_db + ext, tmp + ext)

    conn = sqlite3.connect(tmp)
    rows = conn.execute(
        "SELECT name, value, host, path, expiry, isSecure, isHttpOnly, sameSite FROM moz_cookies WHERE host LIKE '%youtube%' OR host LIKE '%google%'"
    ).fetchall()
    conn.close()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(tmp + ext):
            os.remove(tmp + ext)

    same_site_map = {0: "None", 1: "Lax", 2: "Strict"}
    max_exp = int(time.time()) + 315360000
    pw_cookies = []
    for name, value, host, path, expiry, is_sec, is_http, same_site in rows:
        ss = same_site_map.get(same_site, "Lax")
        if ss == "None" and not is_sec:
            ss = "Lax"
        exp = int(expiry) if expiry else -1
        if exp > 10**11:
            exp = exp // 1000
        if exp <= 0:
            exp = -1
        elif exp > max_exp:
            exp = max_exp
        pw_cookies.append({
            "name": name,
            "value": value,
            "domain": host,
            "path": path or "/",
            "expires": exp,
            "secure": bool(is_sec),
            "httpOnly": bool(is_http),
            "sameSite": ss,
        })

    with sync_playwright() as pw:
        ctx = _launch_persistent_context(pw, temp_ud, headless=True, proxy=config.get_current_proxy())
        try:
            ctx.add_cookies(pw_cookies)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(STUDIO_URL, wait_until="domcontentloaded", timeout=45000)
            time.sleep(5)

            match = re.search(r"studio\.youtube\.com/channel/(UC[\w-]+)", page.url)
            if not match:
                raise RuntimeError(
                    f"Firefox profile '{profile_name}' is not logged into an active YouTube Studio channel (URL: {page.url})."
                )

            channel_id = match.group(1)
            channel_name = custom_label.strip() or f"YouTube ({profile_name})"
            profile_pic = ""
            try:
                name_el = page.locator("#channel-name, ytcp-entity-page #entity-name").first
                if name_el.count() > 0:
                    txt = name_el.inner_text(timeout=3000).strip()
                    if txt:
                        channel_name = custom_label.strip() or txt
            except Exception:
                pass
            try:
                img_el = page.locator("#avatar-btn img, ytcp-img-with-fallback#avatar img").first
                if img_el.count() > 0:
                    src = img_el.get_attribute("src", timeout=2000)
                    if src:
                        profile_pic = src
            except Exception:
                pass

            return {
                "channel_id": channel_id,
                "channel_name": channel_name,
                "profile_pic_url": profile_pic,
            }
        finally:
            try:
                ctx.close()
            except Exception:
                pass


async def connect_channel_from_browser_profile(
    browser: str, profile_name: str, custom_label: str = ""
) -> tuple[bool, dict | str]:
    """Import an existing Chrome or Firefox profile/cookies into profiles/<channel_id>."""
    temp_dir = os.path.join(get_profiles_dir(), f"_import_{int(time.time())}")
    os.makedirs(temp_dir, exist_ok=True)
    try:
        if browser == "chrome":
            info = await asyncio.to_thread(_import_chrome_profile_sync, profile_name, temp_dir, custom_label)
        elif browser == "firefox":
            info = await asyncio.to_thread(_import_firefox_cookies_sync, profile_name, temp_dir, custom_label)
        else:
            raise RuntimeError(f"Unsupported browser: {browser}")

        ch_id = info["channel_id"]
        final_dir = os.path.join(get_profiles_dir(), ch_id)
        if os.path.exists(final_dir):
            shutil.rmtree(final_dir, ignore_errors=True)
        try:
            shutil.move(temp_dir, final_dir)
        except Exception:
            shutil.copytree(temp_dir, final_dir, dirs_exist_ok=True)
            shutil.rmtree(temp_dir, ignore_errors=True)
        info["profile_dir"] = final_dir
        return True, info
    except Exception as e:
        shutil.rmtree(temp_dir, ignore_errors=True)
        return False, str(e)


async def connect_channel_via_browser(custom_label: str = "") -> tuple[bool, dict | str]:
    """Launch interactive browser login directly in a permanent profile folder (no move/copy)."""
    profile_dir = os.path.join(get_profiles_dir(), f"yt_{int(time.time())}")
    os.makedirs(profile_dir, exist_ok=True)

    try:
        info = await asyncio.to_thread(_interactive_browser_login, profile_dir, custom_label)
        info["profile_dir"] = profile_dir
        return True, info
    except Exception as e:
        shutil.rmtree(profile_dir, ignore_errors=True)
        return False, str(e)


def _upload_video_studio_sync(
    channel_id: str,
    profile_dir: str,
    filepath: str,
    title: str,
    description: str,
    tags: list[str],
    privacy_status: str,
    headless: bool,
    proxy: str | None,
) -> str:
    """Upload a video through YouTube Studio UI using Playwright."""
    _ensure_playwright_nodejs()
    from playwright.sync_api import sync_playwright

    if not os.path.isdir(profile_dir):
        raise RuntimeError("Browser profile not found. Please reconnect this channel in Settings.")

    with sync_playwright() as pw:
        context = _launch_persistent_context(pw, profile_dir, headless=headless, proxy=proxy)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            studio_channel_url = f"{STUDIO_URL}/channel/{channel_id}"
            page.goto(studio_channel_url, wait_until="domcontentloaded", timeout=60000)
            time.sleep(3)

            if "accounts.google.com" in page.url or "Oops" in (page.title() or ""):
                raise RuntimeError("YouTube session expired or not signed in. Please reconnect this channel via Browser Login in Settings.")

            # Open Upload Dialog: click Create -> Upload videos, or locate file input directly
            try:
                create_btn = page.locator("#create-icon, button[aria-label='Create']").first
                create_btn.wait_for(state="visible", timeout=20000)
                create_btn.click()
                time.sleep(1)
                upload_menu = page.locator("tp-yt-paper-item#text-item-0, ytcp-ve:has-text('Upload videos')").first
                upload_menu.wait_for(state="visible", timeout=10000)
                upload_menu.click()
            except Exception:
                # Fallback direct upload URL
                page.goto(f"{studio_channel_url}/videos/upload?d=ud", wait_until="domcontentloaded", timeout=60000)

            # Attach video file
            file_input = page.locator("input[type='file'][name='Filedata'], ytcp-uploads-file-picker input[type='file']").first
            file_input.wait_for(state="attached", timeout=20000)
            file_input.set_input_files(filepath)

            # Wait for Details step (Title textbox visible)
            title_box = page.locator("#title-textarea #textbox").first
            title_box.wait_for(state="visible", timeout=60000)
            time.sleep(1)

            # Fill Title (and re-verify in case YouTube Studio auto-fills filename asynchronously)
            clean_title = title[:100].strip()
            for _ in range(2):
                title_box.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                title_box.fill(clean_title)
                time.sleep(0.8)
                try:
                    if title_box.inner_text(timeout=2000).strip() == clean_title:
                        break
                except Exception:
                    break

            # Fill Description
            try:
                desc_box = page.locator("#description-textarea #textbox").first
                desc_box.wait_for(state="visible", timeout=10000)
                desc_box.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                desc_box.fill(description[:5000])
                time.sleep(0.5)
            except Exception:
                pass

            # Select "No, it's not made for kids"
            not_kids = page.locator(
                "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']"
            ).first
            not_kids.scroll_into_view_if_needed()
            not_kids.click()
            time.sleep(0.5)

            # Expand "Show more" and fill YouTube SEO Tags if tags provided
            if tags:
                try:
                    toggle_more = page.locator("#toggle-button").first
                    if toggle_more.count() > 0 and toggle_more.is_visible():
                        toggle_more.scroll_into_view_if_needed()
                        toggle_more.click()
                        time.sleep(0.8)
                    tags_input = page.locator("#tags-container input#text-input, input[aria-label='Tags']").first
                    if tags_input.count() > 0:
                        tags_input.scroll_into_view_if_needed()
                        tags_csv = ""
                        for tg in tags:
                            cand = f"{tags_csv},{tg}" if tags_csv else tg
                            if len(cand) > 460:
                                break
                            tags_csv = cand
                        if tags_csv:
                            tags_input.click()
                            tags_input.fill(tags_csv + ",")
                            page.keyboard.press("Enter")
                            time.sleep(0.4)
                except Exception:
                    pass

            # Click Next 3 times (Details -> Video elements -> Checks -> Visibility)
            for _ in range(3):
                next_btn = page.locator("#next-button").first
                next_btn.wait_for(state="visible", timeout=15000)
                next_btn.click()
                time.sleep(1.5)

            # Select Visibility: UNLISTED, PUBLIC, or PRIVATE
            priv_upper = (privacy_status or "unlisted").upper()
            if priv_upper not in ("UNLISTED", "PUBLIC", "PRIVATE"):
                priv_upper = "UNLISTED"

            priv_radio = page.locator(f"tp-yt-paper-radio-button[name='{priv_upper}']").first
            priv_radio.wait_for(state="visible", timeout=15000)
            priv_radio.click()
            time.sleep(1)

            # Grab Video URL/ID if already shown in dialog
            yt_video_id = ""
            try:
                link_el = page.locator("a.ytcp-video-info[href*='youtu.be/'], a.ytcp-video-info[href*='youtube.com/']").first
                if link_el.count() > 0:
                    href = link_el.get_attribute("href") or ""
                    m = re.search(r"(?:youtu\.be/|v=)([\w-]+)", href)
                    if m:
                        yt_video_id = m.group(1)
            except Exception:
                pass

            # Wait for video upload to finish before clicking Save/Publish (up to 30 min)
            upload_deadline = time.time() + 1800
            while time.time() < upload_deadline:
                try:
                    progress_text = page.locator(".progress-label").first.inner_text(timeout=2000).lower()
                    if "uploading" in progress_text and "100%" not in progress_text:
                        time.sleep(3)
                        continue
                except Exception:
                    pass

                done_btn = page.locator("#done-button").first
                if done_btn.count() > 0:
                    disabled = done_btn.get_attribute("disabled")
                    aria_disabled = done_btn.get_attribute("aria-disabled")
                    if disabled is None and aria_disabled != "true":
                        break
                time.sleep(2)

            # Re-check Video ID right before clicking Done
            if not yt_video_id:
                try:
                    link_el = page.locator("a.ytcp-video-info[href*='youtu.be/']").first
                    if link_el.count() > 0:
                        href = link_el.get_attribute("href") or ""
                        m = re.search(r"youtu\.be/([\w-]+)", href)
                        if m:
                            yt_video_id = m.group(1)
                except Exception:
                    pass

            # Click Save / Publish
            done_btn = page.locator("#done-button").first
            done_btn.click()
            time.sleep(4)

            return yt_video_id
        finally:
            try:
                context.close()
            except Exception:
                pass


def _publish_video_studio_sync(
    channel_id: str,
    profile_dir: str,
    youtube_video_id: str,
    new_privacy: str,
    headless: bool,
    proxy: str | None,
):
    """Change a video's visibility in YouTube Studio (e.g. Unlisted -> Public)."""
    _ensure_playwright_nodejs()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        context = _launch_persistent_context(pw, profile_dir, headless=headless, proxy=proxy)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(f"{STUDIO_URL}/video/{youtube_video_id}/edit", wait_until="domcontentloaded", timeout=60000)
            time.sleep(3)

            if "accounts.google.com" in page.url:
                raise RuntimeError("YouTube session expired. Please reconnect channel in Settings.")

            # Click Visibility dropdown trigger on Video Details page
            vis_trigger = page.locator("ytcp-video-metadata-visibility #select-button, #visibility-container #select-button").first
            vis_trigger.wait_for(state="visible", timeout=20000)
            vis_trigger.click()
            time.sleep(1)

            priv_upper = new_privacy.upper()
            radio = page.locator(f"tp-yt-paper-radio-button[name='{priv_upper}']").first
            radio.wait_for(state="visible", timeout=10000)
            radio.click()
            time.sleep(0.5)

            save_vis = page.locator("ytcp-video-visibility-select #save-button").first
            if save_vis.count() > 0:
                save_vis.click()
                time.sleep(1)

            save_btn = page.locator("#save").first
            save_btn.wait_for(state="visible", timeout=10000)
            save_btn.click()
            time.sleep(3)
        finally:
            try:
                context.close()
            except Exception:
                pass


async def upload_media(media_item: dict) -> tuple[bool, str]:
    """Upload a video file to YouTube Studio using the channel's persistent browser profile."""
    media_id = media_item["id"]
    filepath = media_item["filepath"]
    filename = media_item["filename"]
    page_id = media_item["account_page_id"]

    if not os.path.exists(filepath):
        await db.set_media_status(media_id, "failed", "File not found on disk.")
        return False, "File not found on disk."

    account = await db.get_account(page_id)
    if not account:
        await db.set_media_status(media_id, "failed", "YouTube channel account not found.")
        return False, "Account not found."

    profile_dir = ""
    if account.get("session_data"):
        try:
            profile_dir = json.loads(account["session_data"]).get("profile_dir", "")
        except Exception:
            pass
    if not profile_dir:
        profile_dir = os.path.join(get_profiles_dir(), page_id)

    await db.set_media_status(media_id, "uploading")

    try:
        title, description, tags = parse_youtube_metadata(
            filename,
            media_item.get("caption", ""),
            custom_title=account.get("custom_title", "") or "",
            custom_description=account.get("custom_description", "") or "",
            hashtags=account.get("hashtags", "") or "",
            auto_mode=bool(account.get("auto_hashtags", 0)),
            filepath=filepath,
        )
        await db.add_log(f"[{account.get('page_name', page_id)}] Auto/SEO Title: {title[:80]}")
        privacy_status = account.get("privacy_status") or "unlisted"

        yt_video_id = await asyncio.to_thread(
            _upload_video_studio_sync,
            page_id,
            profile_dir,
            filepath,
            title,
            description,
            tags,
            privacy_status,
            config.headless_browser,
            config.get_current_proxy(),
        )

        await db.set_media_status(media_id, "uploaded", youtube_video_id=yt_video_id)
        await db.add_log(
            f"Uploaded via YouTube Studio ({privacy_status.upper()}): {filename}"
            + (f" -> https://youtu.be/{yt_video_id}" if yt_video_id else "")
        )

        # Post-upload file action
        after_action = account.get("after_upload_action", "move")
        if after_action == "delete":
            try:
                os.remove(filepath)
            except Exception as e:
                await db.add_log(f"Could not delete file {filename}: {e}", "WARNING")
        else:
            dest_dir = get_account_uploaded_folder(
                account.get("video_folder", ""), account.get("uploaded_folder", "")
            )
            dest_path = os.path.join(dest_dir, filename)
            if os.path.exists(dest_path):
                base, ext = os.path.splitext(filename)
                dest_path = os.path.join(dest_dir, f"{base}_{int(time.time())}{ext}")
            try:
                shutil.move(filepath, dest_path)
            except Exception as e:
                await db.add_log(f"Could not move file {filename} to Uploaded folder: {e}", "WARNING")

        return True, f"Uploaded ({privacy_status})"

    except Exception as exc:
        err_str = str(exc)
        offline_markers = (
            "ERR_NAME_NOT_RESOLVED",
            "ERR_INTERNET_DISCONNECTED",
            "ERR_NETWORK_CHANGED",
            "ERR_CONNECTION_TIMED_OUT",
            "ERR_ADDRESS_UNREACHABLE",
        )
        if any(m in err_str for m in offline_markers) or not await asyncio.to_thread(is_internet_available):
            await db.set_media_status(media_id, "pending")
            await db.add_log(f"Offline detected during {filename} — kept as Pending until internet returns.", "WARNING")
            return False, "OFFLINE"

        await db.set_media_status(media_id, "failed", err_str)
        await db.add_log(f"Upload failed for {filename}: {err_str}", "ERROR")
        return False, err_str


async def update_video_privacy(page_id: str, youtube_video_id: str, new_privacy: str = "public") -> tuple[bool, str]:
    """Change privacy status of an already-uploaded YouTube video via Studio."""
    account = await db.get_account(page_id)
    if not account:
        return False, "Channel account not found."

    profile_dir = os.path.join(get_profiles_dir(), page_id)
    if account.get("session_data"):
        try:
            profile_dir = json.loads(account["session_data"]).get("profile_dir", profile_dir)
        except Exception:
            pass

    try:
        await asyncio.to_thread(
            _publish_video_studio_sync,
            page_id,
            profile_dir,
            youtube_video_id,
            new_privacy,
            config.headless_browser,
            config.get_current_proxy(),
        )
        await db.add_log(f"Video {youtube_video_id} visibility changed to {new_privacy.upper()}.")
        return True, f"Video is now {new_privacy.upper()}!"
    except Exception as e:
        return False, str(e)


def fetch_channel_profile_pic(profile_dir: str, page_id: str = "") -> str:
    """Fetch the YouTube channel avatar lightly from its public channel page, falling back to Studio."""
    if page_id and page_id.startswith("UC"):
        try:
            import urllib.request
            import ssl
            import re
            try:
                import certifi
                ctx = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                ctx = ssl._create_unverified_context()
            req = urllib.request.Request(
                f"https://www.youtube.com/channel/{page_id}",
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            html = urllib.request.urlopen(req, timeout=10, context=ctx).read().decode("utf-8", "ignore")
            m = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', html)
            if m and m.group(1).startswith("http"):
                return m.group(1)
        except Exception:
            pass

    if not profile_dir or not os.path.isdir(profile_dir):
        return ""
    profile_pic = ""
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            ignore_default_args=["--enable-automation"],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://studio.youtube.com", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(4000)
            for sel in ["#avatar-btn img", "ytcp-img-with-fallback#avatar img", "img#img"]:
                loc = page.locator(sel).first
                if loc.count() > 0:
                    src = loc.get_attribute("src", timeout=2000)
                    if src and src.startswith("http"):
                        profile_pic = src
                        break
        except Exception:
            pass
        finally:
            try:
                context.close()
            except Exception:
                pass
    return profile_pic
