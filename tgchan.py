# -*- coding: utf-8 -*-
"""جدیدترین کانفیگ‌های کانال‌های رایگان تلگرامی.

صفحهٔ پیش‌نمایش عمومی هر کانال (https://t.me/s/<channel>) خوانده می‌شود و کانفیگ‌های
متنِ تازه‌ترین پیام‌ها بیرون کشیده می‌شوند؛ در refresh با xray تست می‌شوند و فقط
آن‌هایی که ترافیک را عبور می‌دهند در ساب «کانفیگ تلگرامی» می‌مانند.
"""

from __future__ import annotations

import html
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"
CHANNEL_URL = "https://t.me/s/{channel}"

# کانال‌های عمومیِ کانفیگ‌پخش‌کن؛ هر کدام را خواستی اضافه/کم کن
CHANNELS = [
    "freeconfigira",
    "Kurd_V2rayng",
    "ConfingV2RaayNG",
    "v2ray_configs_pool",
    "v2rayfree",
    "ev2rayy",
]

SCHEMES = (
    "vmess://",
    "vless://",
    "trojan://",
    "ss://",
    "ssr://",
    "hysteria://",
    "hysteria2://",
    "hy2://",
    "tuic://",
)
DEAD_HOSTS = ("@127.0.0.1:", "@0.0.0.0:", "@localhost:", "@[::1]:")
TEXT_MARKER = '<div class="tgme_widget_message_text'


def _fetch(url: str, timeout: int = 45) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "ignore")


def _messages(page: str) -> list:
    """تکه‌های HTML متن پیام‌ها (به ترتیب صفحه: قدیمی به تازه)."""
    out = []
    start = 0
    while True:
        index = page.find(TEXT_MARKER, start)
        if index < 0:
            break
        open_end = page.find(">", index)
        end = page.find("</div>", open_end)
        if open_end < 0 or end < 0:
            break
        out.append(page[open_end + 1 : end])
        start = end + len("</div>")
    return out


def _plain(chunk: str) -> str:
    chunk = re.sub(r"<br\s*/?>", "\n", chunk, flags=re.I)
    chunk = re.sub(r"</(?:p|pre|div)>", "\n", chunk, flags=re.I)
    chunk = re.sub(r"<[^>]+>", "", chunk)
    return html.unescape(chunk)


def configs_in(text: str) -> list:
    """کانفیگ‌های یک متن؛ خط‌هایی که با یکی از پروتکل‌ها شروع می‌شوند."""
    found = []
    for raw_line in text.splitlines():
        line = raw_line.replace("\u200c", "").replace("\u200f", "").replace("\u200e", "")
        line = line.strip().strip("\ufeff\"").strip()
        if not line or not line.lower().startswith(SCHEMES):
            continue
        if re.search(r"\s", line) or len(line) < 20:
            continue
        if any(marker in line for marker in DEAD_HOSTS):
            continue
        found.append(line)
    return found


def channel_configs(channel: str) -> list:
    """کانفیگ‌های تازه‌ترین پیام‌های یک کانال (تازه‌ها اول)."""
    page = _fetch(CHANNEL_URL.format(channel=channel))
    found = []
    seen = set()
    for chunk in reversed(_messages(page)):  # تازه‌ترین پیام‌ها اول
        for config in configs_in(_plain(chunk)):
            if config in seen:
                continue
            seen.add(config)
            found.append(config)
    return found


def channel_list() -> list:
    """کانال‌های CHANNELS به‌علاوهٔ کانال‌های فایل tg-channels.txt (هر خط یکی، بدون @)."""
    names = [str(name).strip().lstrip("@") for name in CHANNELS if str(name).strip()]
    try:
        with open("tg-channels.txt", "r", encoding="utf-8") as handle:
            for line in handle:
                name = line.split("#", 1)[0].strip().lstrip("@")
                if name and name not in names:
                    names.append(name)
    except OSError:
        pass
    return names


def collect(limit: int = 400, channels=None, log=print) -> list:
    """کانفیگ‌های تازه‌ترین پیام‌های همهٔ کانال‌ها، بی‌تکراری و با ترتیب تازه‌ها اول."""
    channels = list(channels or channel_list())
    merged = []
    seen = set()
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(channels)))) as pool:
        results = list(pool.map(lambda name: _safe_channel(name, log), channels))
    for name, configs in zip(channels, results):
        fresh = 0
        for config in configs:
            if config in seen:
                continue
            seen.add(config)
            merged.append(config)
            fresh += 1
        log(f"  {'✓' if configs else '✗'} {name}: {fresh} کانفیگ تازه")
        if len(merged) >= limit:
            break
    return merged[:limit]


def _safe_channel(channel: str, log) -> list:
    try:
        return channel_configs(channel)
    except Exception as exc:  # noqa: BLE001 - کانال خوابید/پیش‌نمایش نداد
        log(f"  ⚠️ {channel}: {exc}")
        return []
