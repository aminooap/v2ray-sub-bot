# -*- coding: utf-8 -*-
"""دانلود کلیپ (Reel) و عکس پست عمومی اینستاگرام، بدون ورود و بدون کتابخانهٔ بیرونی.

صفحهٔ «embed» عمومی همان پست خوانده می‌شود: برخلاف صفحهٔ اصلی، به ورود نیاز ندارد و
آدرس فایل ویدیو (cdninstagram) را به‌صورت JSON داخل صفحه دارد. بعد فایل مستقیم از CDN
دانلود می‌شود و ربات آن را در همان چت می‌فرستد.

اجرا برای تست بدون تلگرام:
    python3 insta.py https://www.instagram.com/reel/XXXXXXXXXXX/ [out.mp4]
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.error
import urllib.request

# یوزرایجنت‌های امتحان‌شده: از IP دیتاسنتر، مرورگر دسکتاپ صفحهٔ «ورود» می‌گیرد ولی
# یوزرایجنت موبایل/ربات‌ها صفحهٔ کامل پست (با لینک فایل) را می‌دهند.
USER_AGENTS = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.159",
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "TelegramBot (like TwitterBot)",
)

# سقف آپلود فایل با Bot API تلگرام ۵۰ مگابایت است؛ کمی پایین‌تر می‌گیریم
MAX_BYTES = 48 * 1024 * 1024
HTTP_TIMEOUT = 60
CHUNK = 256 * 1024

POST_URL = re.compile(
    r"instagram\.com/(?:[A-Za-z0-9_.]+/)*(reels?|p|tv)/([A-Za-z0-9_-]{5,})", re.I
)
EMBED_URL = "https://www.instagram.com/{kind}/{code}/embed/captioned/"
VIDEO_TAG = re.compile(r"<video\b[^>]*>", re.I | re.S)
SRC_ATTR = re.compile(r'\bsrc="([^"]+)"', re.I)
VIDEO_JSON = re.compile(r'"video_url"\s*:\s*"((?:[^"\\]|\\.)+)"')
IMAGE_JSON = re.compile(r'"display_url"\s*:\s*"((?:[^"\\]|\\.)+)"')
CAPTION_JSON = re.compile(r'"caption"\s*:\s*"((?:[^"\\]|\\.)*)"')
OG_VIDEO = re.compile(r'<meta[^>]+property="og:video"[^>]+content="([^"]+)"', re.I)
OG_IMAGE = re.compile(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', re.I)
CAPTION_BLOCK = re.compile(r'class="Caption[^"]*"[^>]*>(.*?)</div>', re.I | re.S)
BROKEN = ("may be broken", "may have been removed", "isn't available", "is not available")



class InstaError(Exception):
    """خطای قابل‌گفتن به کاربر (پست حذف شده، لینک اشتباه، اتصال نشد)."""


class TooBig(InstaError):
    """فایل از سقف آپلود تلگرام بزرگ‌تر است."""


def parse(text: str):
    """(kind, code) از هر لینک پست اینستاگرام؛ None اگر لینک پست نباشد."""
    match = POST_URL.search(text or "")
    if not match:
        return None
    kind = match.group(1).lower()
    if kind == "reels":
        kind = "reel"
    return kind, match.group(2)


def _clean(url: str) -> str:
    url = html.unescape(url).replace("\\/", "/").replace("\\u0026", "&")
    return url.strip().strip('"').strip()


def _normalize(page: str) -> str:
    """صفحهٔ اینستاگرام دادهٔ پست را به‌صورت JSON تودرتو (با \\\" و \\/ و \\u0026) دارد."""
    return (
        page.replace("\\\\/", "/")
        .replace("\\/", "/")
        .replace('\\"', '"')
        .replace("\\u0026", "&")
    )


def _page(kind: str, code: str, user_agent: str = USER_AGENTS[0]) -> str:
    url = EMBED_URL.format(kind=kind, code=code)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            return response.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise InstaError(f"اینستاگرام صفحه را نداد (HTTP {exc.code})") from exc
    except Exception as exc:  # noqa: BLE001 - هر خطای شبکه یکسان رفتار می‌کند
        raise InstaError(f"به اینستاگرام وصل نشد ({exc.__class__.__name__})") from exc


def _video_url(page: str) -> str:
    page = _normalize(page)
    for tag in VIDEO_TAG.findall(page):
        found = SRC_ATTR.search(tag)
        if found:
            url = _clean(found.group(1))
            if url.startswith("http"):
                return url
    for regex in (VIDEO_JSON, OG_VIDEO):
        found = regex.search(page)
        if found:
            url = _clean(found.group(1))
            if url.startswith("http"):
                return url
    return ""


def _image_url(page: str) -> str:
    page = _normalize(page)
    for regex in (IMAGE_JSON, OG_IMAGE):
        found = regex.search(page)
        if found:
            url = _clean(found.group(1))
            if url.startswith("http"):
                return url
    return ""


def _caption(page: str) -> str:
    page = _normalize(page)
    match = CAPTION_BLOCK.search(page)
    if match:
        text = re.sub(r"<br\s*/?>", "\n", match.group(1), flags=re.I)
        text = re.sub(r"<[^>]+>", "", text)
        return html.unescape(text).strip()
    found = CAPTION_JSON.search(page)
    if found:
        try:
            return json.loads('"' + found.group(1) + '"').strip()
        except ValueError:
            return ""
    return ""


def media(kind: str, code: str) -> dict:
    """فایل قابل دانلود پست: {"kind","url","ext","caption","code"}."""
    problem = None
    for user_agent in USER_AGENTS:
        try:
            page = _page(kind, code, user_agent)
        except InstaError as exc:
            problem = problem or exc
            continue
        video = _video_url(page)
        if video:
            return {"kind": "video", "url": video, "ext": "mp4", "caption": _caption(page), "code": code}
        image = _image_url(page)
        if image:
            return {"kind": "image", "url": image, "ext": "jpg", "caption": _caption(page), "code": code}
        lowered = page.lower()
        if any(marker in lowered for marker in BROKEN):
            raise InstaError("این پست حذف شده یا خصوصی است")
    if problem:
        raise problem
    raise InstaError("در این پست فایل قابل دانلودی پیدا نشد (شاید استوری یا پست خصوصی باشد)")


def download(url: str, path: str, max_bytes: int = MAX_BYTES, log=print) -> dict:
    """فایل را از CDN می‌گیرد؛ اگر از سقف بزرگ‌تر بود TooBig."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENTS[0],
            "Accept": "*/*",
            "Referer": "https://www.instagram.com/",
        },
    )
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            length = response.headers.get("Content-Length") or ""
            if length.isdigit() and int(length) > max_bytes:
                raise TooBig(f"حجم فایل حدود {int(length) / 1048576:.0f} مگابایت است")
            with open(path, "wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise TooBig(f"حجم فایل بیش از {max_bytes / 1048576:.0f} مگابایت است")
                    handle.write(chunk)
    except TooBig:
        _remove(path)
        raise
    except urllib.error.HTTPError as exc:
        _remove(path)
        raise InstaError(f"گرفتن فایل از CDN نشد (HTTP {exc.code})") from exc
    except InstaError:
        _remove(path)
        raise
    except Exception as exc:  # noqa: BLE001
        _remove(path)
        raise InstaError(f"دانلود فایل قطع شد ({exc.__class__.__name__})") from exc

    if not total:
        _remove(path)
        raise InstaError("فایل خالی بود")
    log(f"دانلود شد: {total / 1048576:.1f} مگابایت")
    return {"path": path, "bytes": total}


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python3 insta.py <link> [out-file]")
        return 2
    found = parse(sys.argv[1])
    if not found:
        print("لینک پست اینستاگرام نبود.")
        return 2
    info = media(*found)
    print(f"{info['kind']} · {info['caption'][:80]!r}")
    print(info["url"][:120])
    if len(sys.argv) > 2:
        download(info["url"], sys.argv[2])
        print("ذخیره شد:", sys.argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
