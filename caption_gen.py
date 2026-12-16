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


_JUNK_META_PATTERNS = (
    r"^packed by bilibili",
    r"^lavf\d+",
    r"^lavc\d+",
    r"^handbrake",
    r"^isomedia file",
    r"^x264",
    r"^x265",
    r"^capcut",
    r"^ffmpeg",
    r"^google$",
)


def _is_junk_metadata(val: str) -> bool:
    s = (val or "").strip()
    if not s:
        return True
    low = s.lower()
    return any(re.search(pat, low) for pat in _JUNK_META_PATTERNS)


def _clean_meta_value(val: str) -> str:
    s = (val or "").strip()
    return "" if _is_junk_metadata(s) else s


def _parse_mp4_ilst_pure_python(filepath: str) -> dict:
    """
    Zero-dependency MP4/MOV QuickTime `moov/udta/meta/ilst` UTF-8 metadata reader.
    Ensures embedded FFmpeg `-metadata title=... -metadata description=...` works
    100% reliably inside PyInstaller `--onefile` even without external libraries.
    """
    import struct

    out = {"title": "", "description": "", "comment": "", "tags": ""}

    def _walk_boxes(buf: bytes, start: int = 0, end: int | None = None):
        if end is None:
            end = len(buf)
        pos = start
        while pos + 8 <= end:
            size, btype = struct.unpack(">I4s", buf[pos : pos + 8])
            hdr = 8
            if size == 1:
                if pos + 16 > end:
                    break
                size = struct.unpack(">Q", buf[pos + 8 : pos + 16])[0]
                hdr = 16
            elif size == 0:
                size = end - pos
            if size < hdr or pos + size > end:
                break
            yield btype, buf[pos + hdr : pos + size]
            pos += size

    def _extract_data_text(atom_payload: bytes) -> str:
        for btype, data in _walk_boxes(atom_payload):
            if btype == b"data" and len(data) > 8:
                dtype = struct.unpack(">I", data[:4])[0]
                if dtype in (1, 2):  # UTF-8 or UTF-16 text
                    enc = "utf-8" if dtype == 1 else "utf-16-be"
                    return data[8:].decode(enc, errors="ignore").strip("\x00").strip()
        return ""

    try:
        fsize = os.path.getsize(filepath)
        with open(filepath, "rb") as f:
            pos = 0
            moov_bytes = b""
            while pos + 8 <= fsize:
                f.seek(pos)
                hdr_bytes = f.read(16)
                if len(hdr_bytes) < 8:
                    break
                size, btype = struct.unpack(">I4s", hdr_bytes[:8])
                hdr = 8
                if size == 1 and len(hdr_bytes) >= 16:
                    size = struct.unpack(">Q", hdr_bytes[8:16])[0]
                    hdr = 16
                elif size == 0:
                    size = fsize - pos
                if size < hdr:
                    break
                if btype == b"moov" and size <= 32 * 1024 * 1024:
                    f.seek(pos + hdr)
                    moov_bytes = f.read(size - hdr)
                    break
                pos += size

        if not moov_bytes:
            return out

        for b1, p1 in _walk_boxes(moov_bytes):
            if b1 == b"udta":
                for b2, p2 in _walk_boxes(p1):
                    if b2 == b"meta" and len(p2) > 4:
                        for b3, p3 in _walk_boxes(p2, 4):
                            if b3 == b"ilst":
                                for item_type, item_payload in _walk_boxes(p3):
                                    txt = _extract_data_text(item_payload)
                                    if not txt:
                                        continue
                                    if item_type in (b"\xa9nam", b"titl") and not out["title"]:
                                        out["title"] = txt
                                    elif item_type in (b"ldes", b"desc", b"\xa9des", b"sdes") and not out["description"]:
                                        out["description"] = txt
                                    elif item_type == b"\xa9cmt" and not out["comment"]:
                                        out["comment"] = txt
                                    elif item_type in (b"keyw", b"\xa9gen") and not out["tags"]:
                                        out["tags"] = txt
    except Exception:
        pass
    return out


def extract_video_metadata(filepath: str) -> dict:
    """
    Read embedded Title, Description/Comments, and Tags from a video file (MP4/MOV/M4V)
    or optional sidecar `<video>.json`. Filters out junk muxer/encoder strings.
    Returns dict with keys: title, description, tags (list[str]).
    """
    meta = {"title": "", "description": "", "tags": []}
    if not filepath or not os.path.exists(filepath):
        return meta

    # 0. Optional sidecar JSON (<video_stem>.json or <filepath>.json)
    try:
        import json
        stem = os.path.splitext(filepath)[0]
        for cand_json in (stem + ".json", filepath + ".json"):
            if os.path.exists(cand_json):
                with open(cand_json, "r", encoding="utf-8") as jf:
                    jdata = json.load(jf)
                if isinstance(jdata, dict):
                    meta["title"] = _clean_meta_value(str(jdata.get("title", "")))
                    meta["description"] = _clean_meta_value(str(jdata.get("description", "")))
                    jtags = jdata.get("tags") or jdata.get("keywords") or []
                    if isinstance(jtags, str):
                        meta["tags"] = [t.strip().lstrip("#") for t in re.split(r"[,;\s]+", jtags) if t.strip()]
                    elif isinstance(jtags, list):
                        meta["tags"] = [str(t).strip().lstrip("#") for t in jtags if str(t).strip()]
                break
    except Exception:
        pass

    # 1. Try mutagen MP4 / QuickTime atoms
    try:
        from mutagen.mp4 import MP4
        mp4 = MP4(filepath)
        tags_dict = mp4.tags or {}

        def _first_clean(keys):
            for k in keys:
                val = tags_dict.get(k)
                if val:
                    item = val[0]
                    if isinstance(item, bytes):
                        item = item.decode("utf-8", errors="ignore")
                    s = _clean_meta_value(str(item))
                    if s:
                        return s
            return ""

        if not meta["title"]:
            meta["title"] = _first_clean(["\xa9nam", "title", "titl"])
        if not meta["description"]:
            meta["description"] = _first_clean(["ldes", "desc", "\xa9des", "\xa9cmt", "comment"])
        if not meta["tags"]:
            raw_tags = _first_clean(["keyw", "\xa9gen", "----:com.apple.iTunes:keywords", "----:com.apple.iTunes:tags"])
            if raw_tags:
                meta["tags"] = [t.strip().lstrip("#") for t in re.split(r"[,;\s]+", raw_tags) if t.strip()]
    except Exception:
        pass

    # 2. Pure-Python MP4 QuickTime atom fallback (guaranteed inside PyInstaller .exe)
    if not meta["title"] or not meta["description"]:
        pure = _parse_mp4_ilst_pure_python(filepath)
        if not meta["title"]:
            meta["title"] = _clean_meta_value(pure["title"])
        if not meta["description"]:
            meta["description"] = _clean_meta_value(pure["description"]) or _clean_meta_value(pure["comment"])
        if not meta["tags"] and _clean_meta_value(pure["tags"]):
            meta["tags"] = [t.strip().lstrip("#") for t in re.split(r"[,;\s]+", pure["tags"]) if t.strip()]

    # 3. Fallback/supplement: scan for XMP packet (dc:title, dc:description, dc:subject)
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
                    if m and _clean_meta_value(m.group(1)):
                        meta["title"] = _clean_meta_value(m.group(1))
                if not meta["description"]:
                    m = re.search(r"<dc:description>.*?<rdf:li[^>]*>(.*?)</rdf:li>", xmp_str, re.DOTALL)
                    if m and _clean_meta_value(m.group(1)):
                        meta["description"] = _clean_meta_value(m.group(1))
                if not meta["tags"]:
                    m = re.search(r"<dc:subject>(.*?)</dc:subject>", xmp_str, re.DOTALL)
                    if m:
                        items = re.findall(r"<rdf:li[^>]*>(.*?)</rdf:li>", m.group(1), re.DOTALL)
                        meta["tags"] = [i.strip().lstrip("#") for i in items if _clean_meta_value(i)]
        except Exception:
            pass

    # 4. Also harvest any #hashtags already inside embedded description into tags
    if meta["description"]:
        desc_hashtags = re.findall(r"#([^\s#,;]+)", meta["description"])
        if desc_hashtags:
            combined = list(dict.fromkeys(meta["tags"] + desc_hashtags))
            meta["tags"] = combined

    return meta


def generate_caption(filename: str, hashtags: str, auto_hashtags: bool = False, filepath: str = "") -> str:
    """Build a full YouTube video description/caption for a video file."""
    emb = extract_video_metadata(filepath) if filepath else {"title": "", "description": "", "tags": []}
    title = emb["title"] or clean_filename(filename)

    if emb["description"]:
        # Avoid appending duplicate hashtags if description already contains hashtags
        has_inline_hashtags = bool(re.search(r"#\S+", emb["description"]))
        if has_inline_hashtags:
            return emb["description"].strip()
        extra_tags = " ".join(f"#{t}" for t in emb["tags"][:10]) if emb["tags"] else (hashtags or "").strip()
        return f"{emb['description']}\n\n{extra_tags}".strip() if extra_tags else emb["description"].strip()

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
        has_inline = bool(re.search(r"#\S+", base_desc))
        tags_str = "" if has_inline else (hashtags or "").strip()
        description = f"{base_desc}\n\n{tags_str}".strip() if tags_str else base_desc
    else:
        title = auto_title
        if emb["description"]:
            has_inline = bool(re.search(r"#\S+", emb["description"]))
            if has_inline:
                description = emb["description"].strip()
            else:
                tags_str = " ".join(f"#{t}" for t in emb["tags"][:15]) if emb["tags"] else (hashtags or "").strip()
                description = f"{emb['description']}\n\n{tags_str}".strip() if tags_str else emb["description"].strip()
        else:
            clean_cap = _clean_meta_value(caption)
            description = clean_cap or auto_title

    inline_tags = [t.strip() for t in re.findall(r"#([^\s#,;]+)", description) if t.strip()]
    tags = list(dict.fromkeys(emb["tags"] + inline_tags))
    if not tags:
        tags = ["youtube", "shorts", "trending"]
    return title[:100], description[:5000], tags[:20]
