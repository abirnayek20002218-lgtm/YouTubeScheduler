"""
config.py — Runtime configuration singleton for YouTubeScheduler.
"""

import os
import json
import sys
from database import get_base_dir, get_account

APP_VERSION = "1.0.0"
GITHUB_REPO = "abirnayek20002218-lgtm/YouTubeScheduler"


class Config:
    def __init__(self):
        self.page_id: str = ""
        self.access_token: str = ""
        self.video_folder: str = ""
        self.uploaded_folder: str = ""
        self.hashtags: str = "#shorts #youtube #viral"
        self.min_delay_minutes: int = 0
        self.max_delay_minutes: int = 1
        self.after_upload_action: str = "move"
        self.scheduler_mode: str = "interval"
        self.daily_target: int = 10
        self.max_per_slot: int = 2
        self.privacy_status: str = "unlisted"

        # Browser Automation Settings
        self.headless_browser: bool = True
        self._load_global_settings()

        # Proxy settings (automatically populated from proxies.txt)
        self.proxies: list[str] = []
        self.current_proxy_index: int = 0
        self._load_proxies()

    def _load_global_settings(self):
        """Load global browser settings from settings.json."""
        try:
            settings_file = os.path.join(get_base_dir(), "settings.json")
            if os.path.exists(settings_file):
                with open(settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.headless_browser = bool(data.get("headless_browser", True))
        except Exception as e:
            print(f"Error loading settings.json: {e}")

    def save_global_settings(self, headless_browser: bool = True) -> bool:
        """Persist global browser settings to settings.json."""
        self.headless_browser = bool(headless_browser)
        try:
            settings_file = os.path.join(get_base_dir(), "settings.json")
            with open(settings_file, "w", encoding="utf-8") as f:
                json.dump({"headless_browser": self.headless_browser}, f, indent=4)
            return True
        except Exception as e:
            print(f"Error saving settings.json: {e}")
            return False

    def _load_proxies(self):
        """Load list of proxy strings from proxies.txt in the application directory."""
        try:
            base_dir = get_base_dir()
            paths_to_try = [
                os.path.join(base_dir, "proxies.txt"),
                os.path.join(os.getcwd(), "proxies.txt"),
            ]
            if getattr(sys, "frozen", False):
                paths_to_try.append(os.path.join(os.path.dirname(base_dir), "proxies.txt"))

            proxies_file = None
            for p in paths_to_try:
                if os.path.exists(p):
                    proxies_file = p
                    break

            if proxies_file:
                with open(proxies_file, "r", encoding="utf-8") as f:
                    self.proxies = [
                        line.strip()
                        for line in f
                        if line.strip() and not line.strip().startswith("#")
                    ]
            else:
                self.proxies = []
        except Exception as e:
            self.proxies = []
            print(f"Error loading proxies.txt: {e}")

    def get_current_proxy(self) -> str | None:
        """Return the current active proxy or None if no proxies are configured."""
        if not self.proxies:
            return None
        idx = self.current_proxy_index % len(self.proxies)
        return self.proxies[idx]

    def rotate_proxy(self):
        """Cycle to the next proxy in the list."""
        if not self.proxies:
            return
        self.current_proxy_index = (self.current_proxy_index + 1) % len(self.proxies)

    async def load_account(self, page_id: str) -> bool:
        """Load configuration for a specific YouTube Channel."""
        data = await get_account(page_id)
        if data:
            self.page_id = data.get("page_id", "")
            self.access_token = data.get("access_token", "")
            self.video_folder = data.get("video_folder", "")
            self.uploaded_folder = data.get("uploaded_folder", "")
            self.hashtags = data.get("hashtags", "#shorts #youtube #viral")
            self.min_delay_minutes = int(data.get("min_delay_minutes", 0))
            self.max_delay_minutes = int(data.get("max_delay_minutes", 1))
            self.after_upload_action = data.get("after_upload_action", "move")
            self.scheduler_mode = data.get("scheduler_mode", "interval")
            self.daily_target = int(data.get("daily_target", 10))
            self.max_per_slot = int(data.get("max_per_slot", 2))
            self.privacy_status = data.get("privacy_status", "unlisted")
            return True
        return False


def get_account_uploaded_folder(video_folder: str, uploaded_folder: str) -> str:
    """Return the uploaded folder path for a given YouTube Channel."""
    video_norm = ""
    if video_folder:
        video_norm = os.path.abspath(video_folder).replace("\\", "/").lower().rstrip("/")

    uploaded_norm = ""
    if uploaded_folder:
        uploaded_norm = os.path.abspath(uploaded_folder).replace("\\", "/").lower().rstrip("/")

    if uploaded_norm and uploaded_norm != video_norm and os.path.isdir(os.path.dirname(uploaded_folder)):
        folder = uploaded_folder
    elif video_folder:
        folder = os.path.join(video_folder, "Uploaded")
    else:
        folder = os.path.join(get_base_dir(), "Uploaded")

    os.makedirs(folder, exist_ok=True)
    return folder


def get_profiles_dir() -> str:
    """Return the root directory where per-channel browser profiles are stored."""
    profiles_dir = os.path.join(get_base_dir(), "profiles")
    os.makedirs(profiles_dir, exist_ok=True)
    return profiles_dir


config = Config()
