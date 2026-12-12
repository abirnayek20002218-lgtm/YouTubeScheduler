"""
caption_gen.py — Automatic YouTube Title, Description & Tags generator for YouTubeScheduler.
"""

import os
import re
import random
from datetime import datetime
import requests

OPENERS = [
    "✨ Check this out!",
    "🔥 You don't want to miss this!",
    "🎬 Enjoy the moment",
    "💫 Something special for you",
    "🎥 Captured just for you",
    "🌟 Watch till the end!",
    "👀 Take a look at this",
    "🚀 Here's something amazing",
    "💥 This one's a vibe",
    "🎯 Worth every second",
]

PROXY_GEO_CACHE = {}


def clean_filename(filename: str) -> str:
    """Convert a raw filename into a clean YouTube title (max 100 chars)."""
    name = os.path.splitext(filename)[0]
    name = re.sub(r"[_\-]+", " ", name)

    tokens = name.split()
    tokens = [t for t in tokens if not re.fullmatch(r"\d+", t)]
    tokens = [t for t in tokens if not re.fullmatch(r"\d{6,}", t)]

    title = " ".join(tokens).strip().title()
    if not title or len(title) < 2:
        title = "Amazing Video"

    return title[:95]


def extract_keywords(filename: str) -> list[str]:
    """Extract key topic words from a filename to search for hashtags/tags."""
    title = clean_filename(filename)
    words = re.findall(r"[a-zA-Z]+", title)

    stop_words = {
        "video", "clip", "the", "a", "and", "of", "to", "for", "in", "on", "with",
        "at", "from", "by", "an", "is", "are", "was", "were", "be", "been", "this",
        "that", "these", "those", "my", "your", "his", "her", "their", "our",
        "amazing", "awesome", "cool", "great", "good", "best", "content", "youtube",
        "short", "shorts",
    }

    keywords = []
    for w in words:
        w_lower = w.lower()
        if w_lower not in stop_words and len(w_lower) > 2:
            keywords.append(w_lower)
    return keywords[:3]


def fetch_related_hashtags(keyword: str) -> list[str]:
    """Fetch related hashtags from best-hashtags.com for a keyword."""
    if not keyword:
        return []
    url = f"https://best-hashtags.com/hashtag/{keyword.lower()}/"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        from config import config
        proxy = config.get_current_proxy()
        proxies_dict = {"http": proxy, "https": proxy} if proxy else None
        response = requests.get(url, headers=headers, timeout=5, proxies=proxies_dict)
        if response.status_code == 200:
            html = response.text
            match1 = re.search(r"<p1>\s*(.*?)\s*</p1>", html, re.DOTALL)
            if match1:
                tags = re.findall(r"#(\w+)", match1.group(1))
                if tags:
                    return tags
            match2 = re.search(r'<meta name="description" content="([^"]+)"', html)
            if match2:
                tags = re.findall(r"#(\w+)", match2.group(1))
                if tags:
                    return tags
    except Exception:
        pass
    return [keyword.lower()]


def get_trending_hashtags() -> list[str]:
    """Generate dynamic YouTube trending hashtags based on current date."""
    now = datetime.now()
    months_tags = {
        1: ["january", "winter", "newyear"],
        2: ["february", "valentines", "wintervibes"],
        3: ["march", "spring", "springtime"],
        4: ["april", "springvibes", "easter"],
        5: ["may", "springtime", "nature"],
        6: ["june", "summer", "summervibes"],
        7: ["july", "summertime"],
        8: ["august", "summervibes"],
        9: ["september", "autumn", "fall"],
        10: ["october", "halloween", "fallvibes"],
        11: ["november", "autumnvibes"],
        12: ["december", "holidayseason", "winter"],
    }
    month_tags = months_tags.get(now.month, ["trending"])
    staples = ["youtube", "shorts", "viral", "trending", "fyp", "subscribe"]
    return month_tags + staples


def get_proxy_geo_data(proxy: str | None) -> dict:
    """Get country code and timezone of the proxy or direct IP using ip-api.com."""
    cache_key = proxy if proxy else "direct"
    if cache_key in PROXY_GEO_CACHE:
        return PROXY_GEO_CACHE[cache_key]

    proxies_dict = {"http": proxy, "https": proxy} if proxy else None
    try:
        response = requests.get("http://ip-api.com/json/", proxies=proxies_dict, timeout=5)
        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "success":
                geo_data = {
                    "country_code": data.get("countryCode", "US").upper(),
                    "timezone": data.get("timezone", "UTC"),
                }
                PROXY_GEO_CACHE[cache_key] = geo_data
                return geo_data
    except Exception:
        pass

    return {"country_code": "US", "timezone": "America/New_York"}


def fetch_google_trends_hashtags(country_code: str, proxy: str | None) -> list[str]:
    """Fetch daily trending searches for a country and format as hashtags."""
    url = f"https://trends.google.com/trending/rss?geo={country_code.upper()}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    proxies_dict = {"http": proxy, "https": proxy} if proxy else None
    try:
        import xml.etree.ElementTree as ET
        response = requests.get(url, headers=headers, timeout=5, proxies=proxies_dict)
        if response.status_code == 200:
            root = ET.fromstring(response.content)
            titles = []
            for item in root.findall(".//item"):
                title_el = item.find("title")
                if title_el is not None and title_el.text:
                    clean_tag = re.sub(r"[^a-zA-Z0-9]", "", title_el.text.title())
                    if clean_tag:
                        titles.append(clean_tag)
            return titles
    except Exception:
        pass
    return []


def extract_video_metadata(filepath: str) -> dict:
    """
    Read embedded Title, Description/Comments, and Tags from a video file (MP4/MOV/M4V).
    Returns dict with keys: title, description, tags (list[str]).
    """
    meta = {"title": "", "description": "", "tags": []}
    if not filepath or not os.path.exists(filepath):
        return meta

    # 1. Try mutagen MP4 / QuickTime atoms
    try:
        from mutagen.mp4 import MP4
        mp4 = MP4(filepath)
        tags_dict = mp4.tags or {}

        def _first_str(keys):
            for k in keys:
                val = tags_dict.get(k)
                if val:
                    item = val[0]
                    if isinstance(item, bytes):
                        item = item.decode("utf-8", errors="ignore")
                    s = str(item).strip()
                    if s:
                        return s
            return ""

        meta["title"] = _first_str(["\xa9nam", "title"])
        meta["description"] = _first_str(["ldes", "desc", "\xa9cmt", "comment"])
        raw_tags = _first_str(["keyw", "\xa9gen", "----:com.apple.iTunes:keywords"])
        if raw_tags:
            meta["tags"] = [t.strip().lstrip("#") for t in re.split(r"[,;\s]+", raw_tags) if t.strip()]
    except Exception:
        pass

    # 2. Fallback/supplement: scan for XMP packet (dc:title, dc:description, dc:subject)
    if not meta["title"] or not meta["description"] or not meta["tags"]:
        try:
            file_size = os.path.getsize(filepath)
            chunks = []
            with open(filepath, "rb") as f:
                chunks.append(f.read(min(file_size, 2 * 1024 * 1024)))
                if file_size > 2 * 1024 * 1024:
                    f.seek(max(0, file_size - 2 * 1024 * 1024))
                    chunks.append(f.read())
            blob = b"".join(chunks)
            start = blob.find(b"<x:xmpmeta")
            end = blob.find(b"</x:xmpmeta>", start) if start != -1 else -1
            if start != -1 and end != -1:
                xmp_str = blob[start : end + 12].decode("utf-8", errors="ignore")
                if not meta["title"]:
                    m = re.search(r"<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>", xmp_str, re.DOTALL)
                    if m and m.group(1).strip():
                        meta["title"] = m.group(1).strip()
                if not meta["description"]:
                    m = re.search(r"<dc:description>.*?<rdf:li[^>]*>(.*?)</rdf:li>", xmp_str, re.DOTALL)
                    if m and m.group(1).strip():
                        meta["description"] = m.group(1).strip()
                if not meta["tags"]:
                    m = re.search(r"<dc:subject>(.*?)</dc:subject>", xmp_str, re.DOTALL)
                    if m:
                        items = re.findall(r"<rdf:li[^>]*>(.*?)</rdf:li>", m.group(1), re.DOTALL)
                        meta["tags"] = [i.strip().lstrip("#") for i in items if i.strip()]
        except Exception:
            pass

    return meta


def generate_caption(filename: str, hashtags: str, auto_hashtags: bool = False, filepath: str = "") -> str:
    """Build a full YouTube video description/caption for a video file."""
    emb = extract_video_metadata(filepath) if filepath else {"title": "", "description": "", "tags": []}
    title = emb["title"] or clean_filename(filename)

    if emb["description"]:
        extra_tags = " ".join(f"#{t}" for t in emb["tags"][:10]) if emb["tags"] else (hashtags or "").strip()
        return f"{emb['description']}\n\n{extra_tags}".strip()

    opener = random.choice(OPENERS)

    if auto_hashtags:
        tags_pool = []
        if hashtags:
            tags_pool.extend(re.findall(r"#(\w+)", hashtags))
        for kw in extract_keywords(filename):
            tags_pool.extend(fetch_related_hashtags(kw)[:5])
        tags_pool.extend(get_trending_hashtags())

        from config import config
        proxy = config.get_current_proxy()
        geo_data = get_proxy_geo_data(proxy)
        tags_pool.extend(fetch_google_trends_hashtags(geo_data["country_code"], proxy)[:5])

        seen = set()
        unique_tags = []
        for t in tags_pool:
            tl = t.lower()
            if tl not in seen:
                seen.add(tl)
                unique_tags.append(t)
        tags_str = " ".join(f"#{t}" for t in unique_tags[:15])
    else:
        tags_str = (hashtags or "#shorts #youtube #viral").strip()

    return f"🎬 {title}\n{opener}\n\n{tags_str}".strip()


def parse_youtube_metadata(
    filename: str,
    caption: str,
    custom_title: str = "",
    custom_description: str = "",
    hashtags: str = "",
    auto_mode: bool = False,
    filepath: str = "",
) -> tuple[str, str, list[str]]:
    """Extract YouTube (title, description, tags_list) using Embedded Metadata, Manual, or Automatic mode."""
    emb = extract_video_metadata(filepath) if filepath else {"title": "", "description": "", "tags": []}
    auto_title = emb["title"] or clean_filename(filename)

    if not auto_mode and (custom_title.strip() or custom_description.strip()):
        title = custom_title.strip().replace("{filename}", auto_title) if custom_title.strip() else auto_title
        base_desc = custom_description.strip().replace("{filename}", auto_title) if custom_description.strip() else (emb["description"] or title)
        tags_str = (hashtags or "").strip()
        description = f"{base_desc}\n\n{tags_str}".strip() if tags_str else base_desc
    else:
        title = auto_title
        if emb["description"]:
            tags_str = " ".join(f"#{t}" for t in emb["tags"][:15]) if emb["tags"] else (hashtags or "").strip()
            description = f"{emb['description']}\n\n{tags_str}".strip() if tags_str else emb["description"]
        else:
            description = caption or auto_title

    tags = list(dict.fromkeys(emb["tags"] + re.findall(r"#(\w+)", description)))
    if not tags:
        tags = ["youtube", "video", "trending"]
    return title[:100], description[:5000], tags[:20]
