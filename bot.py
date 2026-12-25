#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات تلگرام: تازه‌ترین کانفیگ/ساب‌لینک‌های V2Ray را از مخازن گیت‌هاب جمع می‌کند.

اجرا:
    BOT_TOKEN=123456:ABC python3 bot.py                      # همیشه روشن (روی هر هاستی)
    BOT_TOKEN=123456:ABC python3 bot.py --max-minutes 340    # برای GitHub Actions
    python3 bot.py --check                                  # فقط تست منابع، بدون تلگرام

هیچ کتابخانهٔ بیرونی لازم نیست؛ فقط پایتون ۳٫۸ به بالا.
"""

from __future__ import annotations

import argparse
import base64
import html
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import cfip
import geoip
import insta
import mtproto
import proxytest
import tgchan
import zeus
from health import check_endpoints, endpoint_of

USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"
HTTP_TIMEOUT = 45

# آیدی تلگرام خودت برای سفارش ساب اختصاصی (با @). خالی باشد، جملهٔ عمومی نشان داده می‌شود.
SELLER_CONTACT = "@apx_amin"

# ساب «فقط سرورهای آمریکا» که workflow refresh-healthy-sub می‌سازد
US_SUB_URL = "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/healthy-us.txt"
US_COUNTRY = "US"

# لیست آی‌پی تمیز کلادفلر (تست‌شده از نقطه‌های ایران) که همان workflow می‌سازد
CF_URL = "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/cf-ips.json"

# مخزن پنل زئوس و گفتگویی که منتظر توکن کلادفلرش است
ZEUS_REPO = "https://github.com/panel-zeus/Z-E-U-S"
ZEUS_BOT = "https://t.me/ZEUS_PANEL_BOT"
WAITING_TOKEN: set = set()

# گفتگوهایی که منتظر لینک پست اینستاگرام هستند
WAITING_LINK: set = set()

# ساب «کانفیگ تلگرامی»: تازه‌ترین کانفیگ‌های کانال‌های رایگان که ترافیک را عبور دادند
TG_SUB_URL = "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/healthy-tg.txt"

# پروکسی‌های تلگرام (MTProto) تست‌شده از نقطه‌های ایران
PROXY_URL = "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/tg-proxies.json"

# ---------------------------------------------------------------------------
# منابع: هر مخزنی که فایل ساب (متن ساده یا base64) منتشر می‌کند را اینجا اضافه کن.
#   url : فایلی که ربات از آن کانفیگ می‌خواند (متن ساده یا base64، هر دو پشتیبانی می‌شود)
#   sub : لینکی که به کاربر داده می‌شود تا مستقیم در v2rayNG به‌عنوان Subscription اضافه کند
# ---------------------------------------------------------------------------
SOURCES = [
    {
        "repo": "ساب تست‌شدهٔ خود ربات",
        "note": "فقط کانفیگ‌هایی که ترافیک را رد کرده‌اند",
        "url": "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/healthy.txt",
        "sub": "https://raw.githubusercontent.com/aminooap/v2ray-sub-bot/sub/healthy.txt",
        "tested": True,
    },
    {
        "repo": "ermaozi/get_subscribe",
        "note": "خودِ مخزن تستش کرده (reachable)",
        "url": "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/reachable/v2ray.txt",
        "sub": "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/reachable/v2ray.txt",
    },
    {
        "repo": "peasoft/NoMoreWalls",
        "note": "به‌روزرسانی مکرر، تنوع بالا",
        "url": "https://raw.githubusercontent.com/peasoft/NoMoreWalls/master/list.txt",
        "sub": "https://raw.githubusercontent.com/peasoft/NoMoreWalls/master/list.txt",
    },
    {
        "repo": "mfuu/FreeProxies",
        "note": "سبک و تازه",
        "url": "https://raw.githubusercontent.com/mfuu/FreeProxies/master/sub",
        "sub": "https://raw.githubusercontent.com/mfuu/FreeProxies/master/sub",
    },
    {
        "repo": "free-nodes/v2rayfree",
        "note": "روزانه آپدیت می‌شود",
        "url": "https://raw.githubusercontent.com/free-nodes/v2rayfree/main/sub",
        "sub": "https://raw.githubusercontent.com/free-nodes/v2rayfree/main/sub",
    },
    {
        "repo": "ALIILAPRO/v2rayNG-Config",
        "note": "حجیم‌ترین مجموعه",
        "url": "https://raw.githubusercontent.com/ALIILAPRO/v2rayNG-Config/main/sub.txt",
        "sub": "https://raw.githubusercontent.com/ALIILAPRO/v2rayNG-Config/main/sub.txt",
    },
    {
        "repo": "MhdiTaheri/V2rayCollector",
        "note": "تجمیعی",
        "url": "https://raw.githubusercontent.com/MhdiTaheri/V2rayCollector/main/sub/mix",
        "sub": "https://raw.githubusercontent.com/MhdiTaheri/V2rayCollector/main/sub/mixbase64",
    },
    {
        "repo": "mahdibland/V2RayAggregator",
        "note": "تجمیعی، خیلی متنوع",
        "url": "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/sub/sub_merge.txt",
        "sub": "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/sub/sub_merge_base64.txt",
    },
    {
        "repo": "Ruk1ng001/freeSub",
        "note": "کوچک و به‌روز",
        "url": "https://raw.githubusercontent.com/Ruk1ng001/freeSub/main/v2ray",
        "sub": "https://raw.githubusercontent.com/Ruk1ng001/freeSub/main/v2ray",
    },
    {
        "repo": "Pawdroid/Free-servers",
        "note": "پشتیبان",
        "url": "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
        "sub": "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
    },
]

CONFIG_SCHEMES = (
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

# کانفیگ‌های نمونه/تبلیغاتی که هاست‌شان کار نمی‌کند
DEAD_HOST_MARKERS = ("@127.0.0.1:", "@0.0.0.0:", "@localhost:", "@[::1]:")

CACHE_TTL = 60  # ثانیه؛ جلوی درخواست‌های پشت‌سرهم به گیت‌هاب را می‌گیرد

_cache = {"at": 0.0, "payload": None}
_health_cache = {"at": 0.0, "data": None}

START_TEXT = (
    "🌐 <b>V2Ray Sub</b>\n"
    "<blockquote>تازه‌ترین کانفیگ‌ها را از ده مخزن گیت‌هاب جمع می‌کنم، با xray واقعی تست می‌کنم و "
    "فقط آن‌هایی را می‌دهم که ترافیک را عبور می‌دهند.</blockquote>\n"
    "برای شروع یک دکمه بزن 👇"
)

# ---------------------------------------------------------------------------
# گرفتن و آماده‌سازی کانفیگ‌ها
# ---------------------------------------------------------------------------


def http_get(url: str, timeout: int = HTTP_TIMEOUT, retries: int = 3):
    last_error = None
    for attempt in range(retries):
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "text/plain,*/*"},
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), response.headers.get("Last-Modified")
        except Exception as exc:  # noqa: BLE001 - هر خطای شبکه یکسان رفتار می‌کند
            last_error = exc
            if attempt + 1 < retries:
                time.sleep(2 * (attempt + 1))
    raise last_error  # type: ignore[misc]


def maybe_decode_base64(text: str) -> str:
    """بعضی مخازن فایل ساب را base64 می‌دهند؛ اگر این‌طور بود بازش می‌کنیم."""
    compact = re.sub(r"\s+", "", text)
    if not compact or "://" in compact:
        return text
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        return text
    padded = compact + "=" * (-len(compact) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            decoded = decoder(padded).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        if "://" in decoded:
            return decoded
    return text


def extract_configs(text: str) -> list[str]:
    text = text.replace("&amp;", "&")
    configs = []
    for raw_line in text.splitlines():
        line = raw_line.strip().strip("\ufeff\"").strip()
        if not line or not line.lower().startswith(CONFIG_SCHEMES):
            continue
        if re.search(r"\s", line):  # کاراکتر فاصله در URI یعنی کانفیگ خراب
            continue
        if any(marker in line for marker in DEAD_HOST_MARKERS):
            continue
        configs.append(line)
    return configs


def fetch_source(source: dict):
    data, last_modified = http_get(source["url"])
    text = maybe_decode_base64(data.decode("utf-8", "ignore"))
    return extract_configs(text), last_modified


def collect():
    """همهٔ منابع را موازی می‌خواند، تکراری‌ها را حذف می‌کند."""
    now = time.time()
    if _cache["payload"] and now - _cache["at"] < CACHE_TTL:
        return _cache["payload"]

    merged: dict[str, str] = {}
    per_source: list[tuple[str, int]] = []
    by_source: dict[str, list[str]] = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        futures = [(source, pool.submit(fetch_source, source)) for source in SOURCES]

    for source, future in futures:
        try:
            configs, _last_modified = future.result()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source['repo']} ({exc.__class__.__name__})")
            continue
        fresh = 0
        for config in configs:
            if config not in merged:
                merged[config] = source["repo"]
                fresh += 1
        by_source[source["repo"]] = configs
        per_source.append((source["repo"], fresh))

    if not merged:
        raise RuntimeError("هیچ کانفیگی از منابع خوانده نشد")

    payload = {
        "configs": list(merged),
        "per_source": per_source,
        "by_source": by_source,
        "errors": errors,
        "fetched_at": now,
    }
    _cache.update(at=now, payload=payload)
    return payload


def source_health(payload: dict, sample: int = 20, timeout: float = 2.5) -> dict:
    """درصد کانفیگ‌های زندهٔ هر منبع، روی یک نمونهٔ پراکنده (نه همه)."""
    now = time.time()
    if _health_cache["data"] is not None and now - _health_cache["at"] < CACHE_TTL:
        return _health_cache["data"]

    health = {}
    for repo, configs in payload.get("by_source", {}).items():
        step = max(1, len(configs) // sample)
        picked = configs[::step][:sample]
        endpoints = [point for point in (endpoint_of(config) for config in picked) if point]
        if not endpoints:
            health[repo] = None
            continue
        alive = check_endpoints(endpoints, concurrency=150, timeout=timeout)
        unique = len(set(endpoints))
        health[repo] = round(100 * len(alive) / unique)

    _health_cache.update(at=now, data=health)
    return health


# ---------------------------------------------------------------------------
# لایهٔ تلگرام
# ---------------------------------------------------------------------------


class TelegramError(Exception):
    def __init__(self, method: str, code: int, description: str, parameters: dict):
        super().__init__(f"{method}: {code} {description}")
        self.method = method
        self.code = code
        self.description = description
        self.parameters = parameters or {}


def tg(token: str, method: str, payload: dict | None = None, http_timeout: int = 30):
    url = f"https://api.telegram.org/bot{token}/{method}"
    headers = {"User-Agent": USER_AGENT}
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")
        try:
            data = json.loads(raw)
        except ValueError:
            data = {"ok": False, "error_code": exc.code, "description": raw[:300]}
    except Exception as exc:  # noqa: BLE001 - خطای شبکه (timeout/اتصال)
        raise TelegramError(method, 0, str(exc), {}) from exc

    if not data.get("ok"):
        raise TelegramError(
            method,
            int(data.get("error_code") or 0),
            str(data.get("description") or ""),
            data.get("parameters") or {},
        )
    return data.get("result")


class _MultipartBody:
    """بدنهٔ multipart که فایل را تکه‌تکه می‌خواند (برای آپلود کلیپ اینستاگرام)."""

    def __init__(self, path: str, head: bytes, tail: bytes):
        self.head = head
        self.tail = tail
        self.handle = open(path, "rb")
        self.stage = 0
        self.length = len(head) + os.path.getsize(path) + len(tail)

    def read(self, amt: int = 65536) -> bytes:
        while self.stage < 3:
            if self.stage == 0:
                self.stage = 1
                if self.head:
                    return self.head
            if self.stage == 1:
                chunk = self.handle.read(amt if amt and amt > 0 else 65536)
                if chunk:
                    return chunk
                self.stage = 2
            if self.stage == 2:
                self.stage = 3
                if self.tail:
                    return self.tail
        return b""

    def close(self) -> None:
        self.handle.close()


def tg_upload(
    token: str,
    method: str,
    fields: dict,
    file_field: str,
    file_path: str,
    file_name: str,
    content_type: str,
    http_timeout: int = 300,
):
    """فرستادن فایل به تلگرام به‌صورت multipart (sendVideo/sendPhoto)."""
    boundary = "----v2ray" + uuid.uuid4().hex
    lines = []
    for name, value in fields.items():
        lines.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    head = b"".join(lines) + (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
        f'filename="{file_name}"\r\nContent-Type: {content_type}\r\n\r\n'
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()

    body = _MultipartBody(file_path, head, tail)
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=http_timeout)
    try:
        connection.request(
            "POST",
            f"/bot{token}/{method}",
            body=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(body.length),
                "User-Agent": USER_AGENT,
            },
        )
        response = connection.getresponse()
        raw = response.read().decode("utf-8", "ignore")
        code = response.status
    except Exception as exc:  # noqa: BLE001 - قطع اتصال وسط آپلود
        raise TelegramError(method, 0, str(exc), {}) from exc
    finally:
        body.close()
        connection.close()

    try:
        data = json.loads(raw)
    except ValueError:
        data = {"ok": False, "error_code": code, "description": raw[:300]}
    if not data.get("ok"):
        raise TelegramError(
            method,
            int(data.get("error_code") or code or 0),
            str(data.get("description") or ""),
            data.get("parameters") or {},
        )
    return data.get("result")


# ---------------------------------------------------------------------------
# متن‌ها و دکمه‌ها
# ---------------------------------------------------------------------------


def main_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دریافت ساب‌ها", "callback_data": "get"},
                {"text": "🛒 ساب اختصاصی", "callback_data": "buy"},
            ],
            [
                {"text": "🇺🇸 ساب آمریکا", "callback_data": "us"},
                {"text": "☁️ آی‌پی تمیز CF", "callback_data": "cf"},
            ],
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
            ],
            [
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
                {"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"},
            ],
        ]
    }


def result_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "🔄 تازه‌سازی", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "🇺🇸 ساب آمریکا", "callback_data": "us"},
                {"text": "☁️ آی‌پی تمیز CF", "callback_data": "cf"},
            ],
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "🛒 خرید ساب اختصاصی", "callback_data": "buy"},
            ],
            [
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
            ],
            [{"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"}],
        ]
    }


def buy_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "🇺🇸 ساب آمریکا", "callback_data": "us"},
                {"text": "☁️ آی‌پی تمیز CF", "callback_data": "cf"},
            ],
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
            ],
            [
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
                {"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"},
            ],
        ]
    }


def us_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "☁️ آی‌پی تمیز CF", "callback_data": "cf"},
                {"text": "🛒 خرید ساب اختصاصی", "callback_data": "buy"},
            ],
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
            ],
            [
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
                {"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"},
            ],
        ]
    }


def cf_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "🇺🇸 ساب آمریکا", "callback_data": "us"},
                {"text": "🛒 خرید ساب اختصاصی", "callback_data": "buy"},
            ],
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
            ],
            [
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
                {"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"},
            ],
        ]
    }


def tgchan_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "🇺🇸 ساب آمریکا", "callback_data": "us"},
                {"text": "☁️ آی‌پی تمیز CF", "callback_data": "cf"},
            ],
            [
                {"text": "🛒 خرید ساب اختصاصی", "callback_data": "buy"},
                {"text": "📶 پروکسی تلگرام", "callback_data": "mtp"},
            ],
            [
                {"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"},
                {"text": "🛠 نصب پنل زئوس", "callback_data": "zeus"},
            ],
        ]
    }


def proxy_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📲 کانفیگ تلگرامی", "callback_data": "tgc"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🛒 خرید ساب اختصاصی", "callback_data": "buy"},
            ],
            [{"text": "📥 دانلودر اینستاگرام", "callback_data": "ig"}],
        ]
    }


def insta_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
            [{"text": "📶 پروکسی تلگرام", "callback_data": "mtp"}],
        ]
    }


def zeus_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "🔑 فرستادن توکن کلادفلر و نصب", "callback_data": "zeus_token"}],
            [
                {"text": "🐙 مخزن زئوس", "url": ZEUS_REPO},
                {"text": "🤖 ربات رسمی زئوس", "url": ZEUS_BOT},
            ],
            [
                {"text": "📥 دیدن ساب‌ها", "callback_data": "get"},
                {"text": "🏠 شروع", "callback_data": "home"},
            ],
        ]
    }


def zeus_done_keyboard(url: str):
    rows = []
    if url:
        rows.append([{"text": "🌐 باز کردن پنل", "url": url}])
    rows.append(
        [
            {"text": "🛠 نصب دوباره", "callback_data": "zeus"},
            {"text": "🏠 شروع", "callback_data": "home"},
        ]
    )
    return {"inline_keyboard": rows}


def insta_text() -> str:
    return (
        "📥 <b>دانلودر اینستاگرام</b>\n"
        "<blockquote>لینک ریلز یا پست اینستاگرام را کپی کن و همین‌جا بفرست؛ کلیپ را "
        "داخل همین ربات تحویل می‌گیری.</blockquote>\n"
        "\n"
        "🔗 نمونهٔ لینک:\n"
        "<code>https://www.instagram.com/reel/XXXXXXXXXXX/</code>\n"
        "<i>ریلز، پست و igTV (لینک <code>/p/</code> و <code>/tv/</code>) هر سه کار می‌کنند؛ "
        "پست عکس هم به‌صورت عکس فرستاده می‌شود.</i>\n"
        "\n"
        "📦 سقف حجم فایل ۵۰ مگابایت است (محدودیت خود تلگرام).\n"
        "<i>فقط پست‌های عمومی؛ پست خصوصی و استوری دانلود نمی‌شود.</i>"
    )


def insta_wait_text() -> str:
    return (
        "⏳ <b>در حال دانلود…</b>\n"
        "<blockquote>صفحهٔ پست و فایل کلیپ از اینستاگرام گرفته می‌شود؛ چند ثانیه طول می‌کشد.</blockquote>"
    )


def insta_caption(info: dict) -> str:
    """زیرنویس کلیپ: کپشن خود پست (کوتاه‌شده) + لینک اصلی."""
    caption = (info.get("caption") or "").strip()
    if len(caption) > 700:
        caption = caption[:700].rstrip() + "…"
    lines = []
    if caption:
        lines.append(html.escape(caption))
        lines.append("")
    kind = "reel" if info.get("kind") == "video" else "p"
    lines.append(f"🔗 https://www.instagram.com/{kind}/{info.get('code')}/")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# دانلود اینستاگرام
# ---------------------------------------------------------------------------


def send_insta_help(token: str, chat_id, wait: bool = True) -> None:
    if wait:  # پیام بعدی کاربر لینک اینستاگرام حساب می‌شود
        WAITING_LINK.add(chat_id)
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": insta_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": insta_keyboard(),
        },
    )


def handle_insta_link(token: str, chat_id, text: str) -> None:
    """لینک پست را دانلود می‌کند و فایل را در همان چت می‌فرستد."""
    WAITING_LINK.discard(chat_id)
    found = insta.parse(text)
    if not found:
        tg(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": "❌ این لینک پست اینستاگرام نبود.\n"
                "<i>لینکی مثل <code>instagram.com/reel/…</code> بفرست.</i>",
                "parse_mode": "HTML",
                "reply_markup": insta_keyboard(),
            },
        )
        return

    tg(token, "sendChatAction", {"chat_id": chat_id, "action": "upload_video"})
    status = tg(
        token,
        "sendMessage",
        {"chat_id": chat_id, "text": insta_wait_text(), "parse_mode": "HTML"},
    )
    status_id = (status or {}).get("message_id")

    path = ""
    try:
        info = insta.media(*found)
        suffix = "." + info["ext"]
        handle, path = tempfile.mkstemp(prefix="insta-", suffix=suffix)
        os.close(handle)
        insta.download(info["url"], path)

        caption = insta_caption(info)
        method = "sendVideo" if info["kind"] == "video" else "sendPhoto"
        field = "video" if info["kind"] == "video" else "photo"
        content_type = "video/mp4" if info["kind"] == "video" else "image/jpeg"
        fields = {
            "chat_id": str(chat_id),
            "caption": caption,
            "parse_mode": "HTML",
        }
        if info["kind"] == "video":
            fields["supports_streaming"] = "true"
        tg_upload(
            token,
            method,
            fields,
            field,
            path,
            f"instagram{suffix}",
            content_type,
        )
    except insta.TooBig as exc:
        print(f"فایل اینستاگرام بزرگ بود: {exc}", file=sys.stderr)
        tg(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": "⚠️ <b>فایل بزرگ‌تر از سقف تلگرام است</b>\n"
                f"<blockquote>{html.escape(str(exc))}؛ تلگرام با ربات‌ها بیشتر از ۵۰ مگابایت "
                "را قبول نمی‌کند.</blockquote>",
                "parse_mode": "HTML",
                "reply_markup": insta_keyboard(),
            },
        )
    except Exception as exc:  # noqa: BLE001 - هر خطای دانلود/آپلود یک‌جور گزارش می‌شود
        print(f"دانلود اینستاگرام نشد: {exc}", file=sys.stderr)
        tg(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": "❌ <b>دانلود نشد</b>\n"
                f"<blockquote>{html.escape(str(exc))}</blockquote>\n"
                "<i>اگر پست خصوصی یا حذف‌شده باشد همین خطا را می‌دهد. یک لینک دیگر "
                "امتحان کن.</i>",
                "parse_mode": "HTML",
                "reply_markup": insta_keyboard(),
            },
        )
    finally:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        if status_id:  # پیام «در حال دانلود…» پاک می‌شود
            try:
                tg(token, "deleteMessage", {"chat_id": chat_id, "message_id": status_id})
            except Exception as exc:  # noqa: BLE001
                print(f"deleteMessage: {exc}", file=sys.stderr)


def stamp() -> str:
    return time.strftime("%H:%M UTC", time.gmtime())


def buy_text() -> str:
    lines = [
        "🛒 <b>ساب اختصاصی</b>",
        "<blockquote>سرورهای پایدار و بدون شلوغی، به‌جای سرورهای عمومی که هر چند ساعت می‌میرند.</blockquote>",
        "",
        "📦 حجم  <b>۵۰ گیگابایت</b>",
        "⏳ مدت  <b>دو ماه</b>",
        "💳 قیمت  <b>۱۱۰ تومان</b>",
        "",
    ]
    if SELLER_CONTACT:
        lines.append(f"📩 سفارش: <b>{html.escape(SELLER_CONTACT)}</b>")
    else:
        lines.append("📩 برای سفارش، به آیدی پشتیبانی پیام بده.")
    return "\n".join(lines)


def us_text() -> str:
    """پیام ساب آمریکا؛ تعداد کانفیگ‌ها از خود فایل خوانده می‌شود."""
    count = None
    problem = None
    try:
        data, _last_modified = http_get(US_SUB_URL, timeout=25, retries=2)
        count = sum(1 for line in data.decode("utf-8", "ignore").splitlines() if "://" in line)
    except urllib.error.HTTPError as exc:
        problem = f"HTTP {exc.code}"
        print(f"خواندن ساب آمریکا ناموفق: HTTP {exc.code} {exc.reason}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        problem = exc.__class__.__name__
        print(f"خواندن ساب آمریکا ناموفق: {exc}", file=sys.stderr)

    lines = [
        f"🇺🇸 <b>ساب آمریکا</b>  ·  {stamp()}",
        "<blockquote>فقط کانفیگ‌هایی که IP سرورشان در آمریکاست و با xray ترافیک را عبور داده‌اند؛ "
        "هر چهار ساعت دوباره تست می‌شوند.</blockquote>",
        "",
    ]
    if count:
        lines.append(f"📊  <b>{count:,}</b> کانفیگ سالم آمریکایی")
    elif count == 0:
        lines.append("🕒 هنوز کانفیگ سالم آمریکایی پیدا نشده؛ تست بعدی دوباره امتحان می‌کند.")
    elif problem == "HTTP 404":
        lines.append("🕒 هنوز ساخته نشده؛ اجرای بعدیِ تست (هر ۴ ساعت) این فایل را می‌سازد.")
    lines.append(f"<code>{html.escape(US_SUB_URL)}</code>")
    if problem and problem != "HTTP 404":
        lines.append(f"<i>خواندن فایل ناموفق: {html.escape(problem)}</i>")
    lines.append("")
    lines.append("<blockquote>در v2rayNG: Subscriptions → ➕ → لینک را بچسبان</blockquote>")
    return "\n".join(lines)


def cf_text() -> str:
    """پیام آی‌پی تمیز کلادفلر؛ لیست تازه از برنچ sub خوانده می‌شود."""
    ips = None
    nodes = 8
    problem = None
    try:
        data, _last_modified = http_get(CF_URL, timeout=25, retries=2)
        payload = json.loads(data.decode("utf-8", "ignore"))
        ips = payload.get("ips") or []
        nodes = int(payload.get("nodes") or 8)
    except urllib.error.HTTPError as exc:
        problem = f"HTTP {exc.code}"
        print(f"خواندن لیست آی‌پی CF ناموفق: HTTP {exc.code} {exc.reason}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        problem = exc.__class__.__name__
        print(f"خواندن لیست آی‌پی CF ناموفق: {exc}", file=sys.stderr)

    lines = [
        f"☁️ <b>آی‌پی تمیز کلادفلر</b>  ·  {stamp()}",
        f"<blockquote>از {nodes} نقطهٔ ایران (تهران، اصفهان، شیراز، قم) به درگاه ۴۴۳ تست شد؛ "
        "فقط آن‌هایی که از بیشتر نقطه‌ها جواب دادند، سریع‌ترین اول.</blockquote>",
        "",
    ]
    if ips:
        for item in ips[:15]:
            ip = html.escape(str(item.get("ip") or ""))
            ok = item.get("ok")
            took = item.get("time")
            details = []
            if ok:
                details.append(f"{ok}/{nodes}")
            if took is not None:
                details.append(f"{float(took):.2f}s")
            suffix = f"  ·  {' · '.join(details)}" if details else ""
            lines.append(f"<code>{ip}</code>{suffix}")
        if len(ips) > 15:
            lines.append(f"<i>و {len(ips) - 15:,} آی‌پی دیگر در cf-ips.txt</i>")
        lines.append("")
        lines.append(
            "<blockquote>در کانفیگ کلادفلر (VLESS/VMess روی ws): Address را با یکی از این IPها "
            "عوض کن و Host و SNI همان دامنهٔ خودت بماند.</blockquote>"
        )
    elif ips == []:
        lines.append("🕒 هنوز آی‌پی سالمی پیدا نشده؛ تست بعدی (هر ۴ ساعت) دوباره امتحان می‌کند.")
    elif problem == "HTTP 404":
        lines.append("🕒 هنوز ساخته نشده؛ اجرای بعدیِ تست (هر ۴ ساعت) این لیست را می‌سازد.")
    if problem and problem != "HTTP 404":
        lines.append(f"<i>خواندن لیست ناموفق: {html.escape(problem)}</i>")
    return "\n".join(lines)


def proxy_text() -> str:
    """پیام پروکسی‌های تلگرام؛ لیست تازه از برنچ sub خوانده می‌شود."""
    proxies = None
    nodes = 8
    problem = None
    try:
        data, _last_modified = http_get(PROXY_URL, timeout=25, retries=2)
        payload = json.loads(data.decode("utf-8", "ignore"))
        proxies = payload.get("proxies") or []
        nodes = int(payload.get("nodes") or 8)
    except urllib.error.HTTPError as exc:
        problem = f"HTTP {exc.code}"
        print(f"خواندن پروکسی‌ها ناموفق: HTTP {exc.code} {exc.reason}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        problem = exc.__class__.__name__
        print(f"خواندن پروکسی‌ها ناموفق: {exc}", file=sys.stderr)

    lines = [
        f"📶 <b>پروکسی تلگرام</b>  ·  {stamp()}",
        f"<blockquote>تازه‌ترین پروکسی‌های MTProto کانال‌ها که از نقطه‌های ایران جواب دادند؛ "
        "روی هر کدام بزنی تلگرام می‌پرسد «Add proxy».</blockquote>",
        "",
    ]
    if proxies:
        for item in proxies[:15]:
            link = html.escape(str(item.get("link") or ""))
            name = html.escape(f"{item.get('server')}:{item.get('port')}")
            ok = item.get("ok")
            took = item.get("time")
            details = []
            if took is not None:
                details.append(f"{float(took) * 1000:.0f}ms")
            if ok:
                details.append(f"{ok}/{nodes}")
            suffix = f"  ·  {' · '.join(details)}" if details else ""
            if link:
                lines.append(f'<a href="{link}">{name}</a>{suffix}')
            else:
                lines.append(f"<code>{name}</code>{suffix}")
        if len(proxies) > 15:
            lines.append(f"<i>و {len(proxies) - 15:,} پروکسی دیگر در فایل tg-proxies.json</i>")
        lines.append("")
        lines.append("<blockquote>پینگ از نقطه‌های ایران (تهران، اصفهان، شیراز، قم) اندازه‌گیری شده است.</blockquote>")
    elif proxies == []:
        lines.append("🕒 این بار پروکسی‌ای در کانال‌ها جواب نداد؛ اجرای بعدی دوباره امتحان می‌کند.")
    elif problem == "HTTP 404":
        lines.append("🕒 هنوز ساخته نشده؛ اجرای بعدیِ تست (هر ۴ ساعت) این فایل را می‌سازد.")
    if problem and problem != "HTTP 404":
        lines.append(f"<i>خواندن فایل ناموفق: {html.escape(problem)}</i>")
    return "\n".join(lines)


def tgchan_text() -> str:
    """پیام کانفیگ‌های تلگرامی؛ تعداد کانفیگ‌ها از خود فایل خوانده می‌شود."""
    count = None
    problem = None
    try:
        data, _last_modified = http_get(TG_SUB_URL, timeout=25, retries=2)
        count = sum(1 for line in data.decode("utf-8", "ignore").splitlines() if "://" in line)
    except urllib.error.HTTPError as exc:
        problem = f"HTTP {exc.code}"
        print(f"خواندن ساب تلگرامی ناموفق: HTTP {exc.code} {exc.reason}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        problem = exc.__class__.__name__
        print(f"خواندن ساب تلگرامی ناموفق: {exc}", file=sys.stderr)

    lines = [
        f"📲 <b>کانفیگ تلگرامی</b>  ·  {stamp()}",
        "<blockquote>تازه‌ترین کانفیگ‌های کانال‌های رایگان تلگرامی؛ قبل از فرستادن با xray "
        "تست می‌شوند و فقط آن‌هایی می‌مانند که ترافیک را عبور دهند.</blockquote>",
        "",
    ]
    if count:
        lines.append(f"📊  <b>{count:,}</b> کانفیگ سالم از کانال‌ها")
    elif count == 0:
        lines.append("🕒 این بار هیچ کانفیگ کانال‌ها تست را نگذراند؛ اجرای بعدی دوباره امتحان می‌کند.")
    elif problem == "HTTP 404":
        lines.append("🕒 هنوز ساخته نشده؛ اجرای بعدیِ تست (هر ۴ ساعت) این فایل را می‌سازد.")
    lines.append(f"<code>{html.escape(TG_SUB_URL)}</code>")
    if problem and problem != "HTTP 404":
        lines.append(f"<i>خواندن فایل ناموفق: {html.escape(problem)}</i>")
    lines.append("")
    lines.append("<blockquote>در v2rayNG: Subscriptions → ➕ → لینک را بچسبان</blockquote>")
    return "\n".join(lines)


def zeus_text() -> str:
    return (
        "🛠 <b>نصب پنل زئوس</b>\n"
        "<blockquote>پنل زئوس (panel-zeus/Z-E-U-S) یک پنل VLESS/Trojan/Shadowsocks روی "
        "Cloudflare Workers است. این ربات آن را از گیت‌هاب روی اکانت کلادفلر خودت نصب می‌کند: "
        "یک دیتابیس D1 می‌سازد و ورکر را بار می‌کند.</blockquote>\n"
        "\n"
        "برای نصب، یک <b>توکن کلادفلر</b> لازم است با این دسترسی‌ها:\n"
        "• Account › <b>Workers Scripts</b> › Edit\n"
        "• Account › <b>D1</b> › Edit\n"
        "• Account › <b>Account Settings</b> › Read\n"
        "\n"
        "از <a href=\"https://dash.cloudflare.com/profile/api-tokens\">API Tokens</a> توکن را "
        "بساز، بعد دکمهٔ زیر را بزن و توکن را همین‌جا بفرست؛ ربات پیامت را پاک می‌کند.\n"
        "<i>اگر نمی‌خواهی توکن بدهی، با ربات رسمی زئوس هم می‌شود.</i>"
    )


def zeus_token_text() -> str:
    return (
        "🔑 <b>توکن کلادفلر را بفرست</b>\n"
        "<blockquote>فقط همین یک پیام؛ توکن شبیه "
        "<code>aBcD…</code> است (حدود ۴۰ کاراکتر). بعد از خواندن، پیامت پاک می‌شود.</blockquote>"
    )


def zeus_wait_text() -> str:
    return (
        "⏳ <b>در حال نصب پنل زئوس…</b>\n"
        "<blockquote>دیتابیس D1 ساخته می‌شود و ورکر از گیت‌هاب بار می‌شود؛ "
        "حدود نیم دقیقه طول می‌کشد.</blockquote>"
    )


def zeus_done_text(result: dict) -> str:
    url = result.get("url") or ""
    lines = [
        "✅ <b>پنل زئوس نصب شد</b>",
        f"<blockquote>اکانت: <b>{html.escape(str(result.get('account') or '—'))}</b>\n"
        f"دیتابیس D1: <code>{html.escape(str(result.get('database') or ''))}</code>\n"
        f"ورکر: <code>{html.escape(str(result.get('script') or ''))}</code></blockquote>",
        "",
    ]
    if url:
        lines.append(f"🔗 <code>{html.escape(url)}</code>")
        lines.append("")
    lines.append(
        "<blockquote>اولین بار که بازش کنی، یک رمز مدیریتی از تو می‌خواهد؛ همان را بگذار و "
        "یادداشت کن (اگر گم شود باید ریست شود). بعد از ورود، از پنل کاربر بساز و لینک سابش "
        "را در v2rayNG بگذار.</blockquote>"
    )
    return "\n".join(lines)


def zeus_error_text(message: str) -> str:
    return (
        "❌ <b>نصب پنل زئوس نشد</b>\n"
        f"<blockquote>{html.escape(message)}</blockquote>\n"
        "<i>اگر خطا از دسترسی توکن است، توکن را با Workers Scripts (Edit)، D1 (Edit) و "
        "Account Settings (Read) دوباره بساز و با دکمهٔ «🛠 نصب پنل زئوس» دوباره امتحان کن.</i>"
    )


def result_text(payload: dict, health: dict) -> str:
    counts = dict(payload["per_source"])
    rows = []
    dropped = 0
    for source in SOURCES:
        percent = health.get(source["repo"])
        if percent == 0:  # تست شد و هیچ کانفیگی جواب نداد
            dropped += 1
            continue
        rows.append((source, counts.get(source["repo"]), percent))

    total = len(payload["configs"])
    lines = [
        f"🌐 <b>ساب‌های V2Ray</b>  ·  {stamp()}",
        f"<blockquote>{len(rows)} ساب · {total:,} کانفیگ · سرورها همین حالا تست شدند</blockquote>",
        "",
    ]
    for index, (source, count, percent) in enumerate(rows, 1):
        name = html.escape(source["repo"])
        if source.get("tested"):
            lines.append(f"<b>{index}. {name}</b> ⭐")
        else:
            lines.append(f"<b>{index}. {name}</b>")
        lines.append(f"<code>{html.escape(source.get('sub') or source['url'])}</code>")
        details = []
        if count is not None:
            details.append(f"{count:,} کانفیگ")
        if percent is not None:
            details.append(f"{percent}٪ سالم")
        if source.get("note"):
            details.append(html.escape(source["note"]))
        if details:
            lines.append("<i>" + " · ".join(details) + "</i>")
        lines.append("")

    if dropped:
        lines.append(f"🧹 {dropped} ساب تست را نگذراند و حذف شد.")
    if payload["errors"]:
        lines.append("⚠️ " + html.escape("، ".join(payload["errors"])))
    lines.append("")
    lines.append("<blockquote>در v2rayNG: Subscriptions → ➕ → لینک را بچسبان</blockquote>")
    return "\n".join(lines).rstrip()


def usage_text() -> str:
    return (
        "📖 <b>راهنما</b>\n"
        "<blockquote>"
        "📥 دریافت ساب‌ها — فهرست ساب‌های تست‌شده\n"
        "🇺🇸 ساب آمریکا — فقط سرورهای آمریکا\n"
        "☁️ آی‌پی تمیز CF — آی‌پی‌های کلادفلر تست‌شده از ایران\n"
        "📲 کانفیگ تلگرامی — تازه‌ترین کانفیگ‌های کانال‌های رایگان\n"
        "📶 پروکسی تلگرام — پروکسی‌های MTProto تست‌شده از ایران\n"
        "📥 دانلودر اینستاگرام — لینک ریلز/پست را بفرست، کلیپ را بگیر\n"
        "🛠 نصب پنل زئوس — نصب پنل زئوس روی ورکر کلادفلر خودت\n"
        "🔄 تازه‌سازی — تست دوباره و گرفتن لیست نو\n"
        "🛒 ساب اختصاصی — خرید ساب شخصی\n"
        "🏠 شروع — برگشت به صفحهٔ اول"
        "</blockquote>"
    )


# ---------------------------------------------------------------------------
# پاسخ به پیام‌ها
# ---------------------------------------------------------------------------


def deliver(token: str, chat_id) -> None:
    tg(token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
    payload = collect()
    health = source_health(payload)
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": result_text(payload, health),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": result_keyboard(),
        },
    )


def send_buy(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": buy_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": buy_keyboard(),
        },
    )


def send_us(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": us_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": us_keyboard(),
        },
    )


def send_cf(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": cf_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": cf_keyboard(),
        },
    )


def send_tgchan(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": tgchan_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": tgchan_keyboard(),
        },
    )


def send_proxy(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": proxy_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": proxy_keyboard(),
        },
    )


def send_zeus(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": zeus_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": zeus_keyboard(),
        },
    )


def send_zeus_token_prompt(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": zeus_token_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": [[{"text": "🏠 شروع", "callback_data": "home"}]]},
        },
    )


def install_zeus(token: str, chat_id, cf_token: str, message_id=None) -> None:
    """نصب پنل روی اکانت کلادفلر کاربر و گفتن نتیجه."""
    WAITING_TOKEN.discard(chat_id)
    if message_id:  # پیام توکن را از چت پاک کن
        try:
            tg(token, "deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        except Exception as exc:  # noqa: BLE001
            print(f"deleteMessage: {exc}", file=sys.stderr)
    tg(token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
    waiting = tg(
        token,
        "sendMessage",
        {"chat_id": chat_id, "text": zeus_wait_text(), "parse_mode": "HTML"},
    )
    try:
        result = zeus.install(cf_token)
    except Exception as exc:  # noqa: BLE001
        print(f"نصب زئوس نشد: {exc}", file=sys.stderr)
        text = zeus_error_text(str(exc))
        keyboard = zeus_keyboard()
    else:
        text = zeus_done_text(result)
        keyboard = zeus_done_keyboard(result.get("url") or "")

    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": keyboard,
    }
    try:
        tg(
            token,
            "editMessageText",
            dict(payload, message_id=(waiting or {}).get("message_id")),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"editMessageText: {exc}", file=sys.stderr)
        tg(token, "sendMessage", payload)


def ack(token: str, callback_id: str, text: str | None = None) -> None:
    """تأیید دکمه؛ اگر دکمه قدیمی شده باشد، خطا فقط لاگ می‌شود تا درخواست کاربر اجرا شود."""
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text
    try:
        tg(token, "answerCallbackQuery", payload)
    except TelegramError as exc:
        print(f"answerCallbackQuery: {exc}", file=sys.stderr)


def send_home(token: str, chat_id) -> None:
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": START_TEXT,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": main_keyboard(),
        },
    )


def looks_like_token(text: str) -> bool:
    """توکن کلادفلر حدود ۴۰ کاراکتر [A-Za-z0-9_-] است و فاصله ندارد."""
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{30,80}", text.strip()))


def handle_update(token: str, update: dict) -> None:
    message = update.get("message") or update.get("edited_message")
    callback = update.get("callback_query")

    if callback:
        chat_id = (callback.get("message") or {}).get("chat", {}).get("id")
        if chat_id is None:
            return
        action = callback.get("data") or ""
        if action == "buy":
            ack(token, callback["id"])
            send_buy(token, chat_id)
            return
        if action == "us":
            ack(token, callback["id"])
            send_us(token, chat_id)
            return
        if action == "cf":
            ack(token, callback["id"])
            send_cf(token, chat_id)
            return
        if action == "zeus":
            ack(token, callback["id"])
            send_zeus(token, chat_id)
            return
        if action == "tgc":
            ack(token, callback["id"])
            send_tgchan(token, chat_id)
            return
        if action == "mtp":
            ack(token, callback["id"])
            send_proxy(token, chat_id)
            return
        if action == "ig":
            ack(token, callback["id"])
            send_insta_help(token, chat_id)
            return
        if action == "zeus_token":
            ack(token, callback["id"])
            WAITING_TOKEN.add(chat_id)
            send_zeus_token_prompt(token, chat_id)
            return
        if action == "home":
            ack(token, callback["id"])
            send_home(token, chat_id)
            return
        ack(token, callback["id"], "⏳ در حال تست ساب‌ها…")
        try:
            deliver(token, chat_id)
        except Exception as exc:  # noqa: BLE001
            print(f"خطا در تحویل ساب: {exc}", file=sys.stderr)
            tg(
                token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": "❌ نشد ساب را بگیرم. یک دقیقهٔ دیگر دوباره امتحان کن.",
                    "reply_markup": main_keyboard(),
                },
            )
        return

    if not message:
        return

    chat_id = message.get("chat", {}).get("id")
    text = (message.get("text") or "").strip()
    if not text:
        return

    command = text.split()[0].split("@")[0].lower()

    # لینک اینستاگرام: بعد از دکمهٔ «📥 دانلودر اینستاگرام» یا هر لینکی که پست باشد
    if not command.startswith("/") and (
        insta.parse(text) or (chat_id in WAITING_LINK and not looks_like_token(text))
    ):
        handle_insta_link(token, chat_id, text)
        return

    # توکن کلادفلر: بعد از دکمهٔ «🔑 فرستادن توکن» یا هر پیامی که شکل توکن است
    if not command.startswith("/") and (chat_id in WAITING_TOKEN or looks_like_token(text)):
        install_zeus(token, chat_id, text, message.get("message_id"))
        return

    if command in ("/start", "/menu"):
        send_home(token, chat_id)
    elif command == "/help":
        tg(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": usage_text(),
                "parse_mode": "HTML",
                "reply_markup": main_keyboard(),
            },
        )
    elif command in ("/buy", "/shop"):
        send_buy(token, chat_id)
    elif command in ("/us", "/usa", "/america"):
        send_us(token, chat_id)
    elif command in ("/cf", "/cfip", "/cloudflare"):
        send_cf(token, chat_id)
    elif command in ("/zeus", "/zeus_panel", "/panel"):
        send_zeus(token, chat_id)
    elif command in ("/tg", "/tgchan", "/telegram"):
        send_tgchan(token, chat_id)
    elif command in ("/proxy", "/proxies", "/mtproto"):
        send_proxy(token, chat_id)
    elif command in ("/ig", "/insta", "/instagram", "/reels"):
        send_insta_help(token, chat_id)
    elif command in ("/get", "/sub", "/new", "/refresh"):
        try:
            deliver(token, chat_id)
        except Exception as exc:  # noqa: BLE001
            print(f"خطا در تحویل ساب: {exc}", file=sys.stderr)
            tg(
                token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": "❌ نشد ساب را بگیرم. یک دقیقهٔ دیگر دوباره امتحان کن.",
                    "reply_markup": main_keyboard(),
                },
            )
    else:
        send_home(token, chat_id)


# ---------------------------------------------------------------------------
# حلقهٔ اصلی
# ---------------------------------------------------------------------------


def last_update_offset(token: str) -> int:
    """پیام‌های قدیمیِ قبل از روشن‌شدن ربات را نادیده می‌گیرد."""
    try:
        result = tg(token, "getUpdates", {"offset": -1, "timeout": 0, "limit": 1})
    except Exception as exc:  # noqa: BLE001
        print(f"skip backlog failed: {exc}", file=sys.stderr)
        return 0
    if result:
        return int(result[-1]["update_id"]) + 1
    return 0


def run(token: str, max_minutes: int) -> int:
    deadline = time.time() + max_minutes * 60 if max_minutes > 0 else None
    offset = last_update_offset(token)
    print(f"ربات روشن شد (offset={offset})", flush=True)

    while True:
        if deadline and time.time() >= deadline:
            print("⏰ به سقف زمان رسیدیم؛ خروج تمیز.", flush=True)
            return 0
        try:
            updates = tg(
                token,
                "getUpdates",
                {"offset": offset, "timeout": 50, "allowed_updates": ["message", "callback_query"]},
                http_timeout=70,
            )
        except TelegramError as exc:
            if exc.code in (401, 404):  # توکن اشتباه؛ اجرا را شکست‌خورده اعلام می‌کنیم
                print(
                    f"❌ توکن ربات معتبر نیست ({exc.code}: {exc.description}) — مقدار Secret با نام BOT_TOKEN را چک کن.",
                    file=sys.stderr,
                )
                return 1
            if exc.code == 409:  # نمونهٔ دیگری در حال اجراست
                print("409 conflict؛ ۱۰ ثانیه صبر…", file=sys.stderr)
                time.sleep(10)
            elif exc.code == 429:
                wait = int(exc.parameters.get("retry_after") or 5)
                time.sleep(wait)
            else:
                print(f"getUpdates خطا: {exc}", file=sys.stderr)
                time.sleep(5)
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"getUpdates خطای غیرمنتظره: {exc}", file=sys.stderr)
            time.sleep(5)
            continue

        for update in updates or []:
            offset = int(update["update_id"]) + 1
            try:
                handle_update(token, update)
            except TelegramError as exc:
                print(f"خطای تلگرام: {exc}", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001
                print(f"خطا در پردازش آپدیت: {exc}", file=sys.stderr)


def check_sources() -> int:
    print("تست منابع (بدون تلگرام):")
    failures = 0
    for source in SOURCES:
        started = time.time()
        try:
            configs, last_modified = fetch_source(source)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  ✗ {source['repo']}: {exc}")
            continue
        took = time.time() - started
        print(f"  ✓ {source['repo']}: {len(configs):,} کانفیگ در {took:.1f}s (Last-Modified: {last_modified or 'نامشخص'})")
    if failures == len(SOURCES):
        print("هیچ منبعی کار نکرد.")
        return 1
    payload = collect()
    print(f"مجموع یکتا: {len(payload['configs']):,}")
    return 0


def write_sub(out_dir: str, name: str, configs: list) -> None:
    """یک ساب یک‌خط‌یک‌کانفیگ + نسخهٔ base64 در out_dir می‌نویسد."""
    text = "\n".join(configs) + ("\n" if configs else "")
    with open(os.path.join(out_dir, f"{name}.txt"), "w", encoding="utf-8") as handle:
        handle.write(text)
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    with open(os.path.join(out_dir, f"{name}-base64.txt"), "w", encoding="utf-8") as handle:
        handle.write(encoded + "\n")


def write_cf(out_dir: str, payload: dict) -> None:
    """لیست آی‌پی تمیز کلادفلر را در cf-ips.txt و cf-ips.json می‌نویسد."""
    ips = payload.get("ips") or []
    with open(os.path.join(out_dir, "cf-ips.txt"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(item["ip"] for item in ips) + ("\n" if ips else ""))
    with open(os.path.join(out_dir, "cf-ips.json"), "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    print(
        f"آی‌پی تمیز کلادفلر: {len(ips):,} آی‌پی (از {payload.get('need')} نقطه به بالا) "
        f"→ {out_dir}/cf-ips.json"
    )


def keep_old_sub(out_dir: str, names) -> None:
    """فایل‌های قبلیِ برنچ sub را می‌آورد تا وقتی خروجی خالی است پاک نشوند."""
    repo = os.environ.get("GITHUB_REPOSITORY") or "aminooap/v2ray-sub-bot"
    base = f"https://raw.githubusercontent.com/{repo}/sub"
    for name in names:
        try:
            data, _last_modified = http_get(f"{base}/{name}", timeout=20, retries=1)
        except Exception as exc:  # noqa: BLE001
            print(f"  (فایل قبلی {name} نرسید: {exc})", file=sys.stderr)
            continue
        with open(os.path.join(out_dir, name), "wb") as handle:
            handle.write(data)


def refresh(out_dir: str, limit: int = 2000) -> int:
    """همهٔ کانفیگ‌ها را تست می‌کند و فقط آن‌هایی را که ترافیک را عبور می‌دهند می‌نویسد."""
    payload = collect()
    configs = payload["configs"]
    pairs = [(config, endpoint_of(config)) for config in configs]
    endpoints = [point for _, point in pairs if point]
    unique = list(dict.fromkeys(endpoints))
    print(f"{len(configs):,} کانفیگ از {len(payload['by_source'])} منبع، {len(unique):,} سرور یکتا")

    started = time.time()
    alive = check_endpoints(unique, concurrency=250, timeout=3.0)
    print(f"سرور روشن (TCP): {len(alive):,} از {len(unique):,} در {time.time() - started:.0f} ثانیه")

    candidates = [config for config, point in pairs if point in alive]
    xray_bin = os.environ.get("XRAY_BIN") or shutil.which("xray")
    if xray_bin and os.path.exists(xray_bin):
        passed = proxytest.test_uris(xray_bin, candidates)
        print(f"ترافیک عبور کرد: {len(passed):,} از {len(candidates):,}")
    else:
        passed = candidates
        print("⚠️ xray پیدا نشد؛ فقط تست TCP انجام شد و ترافیک واقعی آزمایش نشد.", file=sys.stderr)

    keep = []
    seen = set()
    for config in passed:
        if config in seen:
            continue
        seen.add(config)
        keep.append(config)
        if len(keep) >= limit:
            break

    if not keep:
        print("هیچ کانفیگ سالمی پیدا نشد؛ فایلی نوشته نشد.", file=sys.stderr)
        return 1

    os.makedirs(out_dir, exist_ok=True)
    write_sub(out_dir, "healthy", keep)
    print(f"نوشته شد: {len(keep):,} کانفیگ → {out_dir}/healthy.txt")

    # ساب آمریکا: فقط از میان همان کانفیگ‌هایی که ترافیک را عبور دادند
    details = geoip.country_details(passed, endpoint_of)
    usa = [config for config in passed if details.get(config, {}).get("country") == US_COUNTRY]
    write_sub(out_dir, "healthy-us", usa)
    print(f"آی‌پی آمریکا: {len(usa):,} کانفیگ از {len(passed):,} عبورکرده → {out_dir}/healthy-us.txt")

    # لیست آی‌پی تمیز کلادفلر (تست از ۸ نقطهٔ ایران در check-host.net)
    try:
        payload_cf = cfip.scan()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ تست کلادفلر خطا داد: {exc}", file=sys.stderr)
        payload_cf = {"nodes": 8, "need": 6, "ips": []}
    if payload_cf.get("ips"):
        write_cf(out_dir, payload_cf)
    else:
        print("⚠️ آی‌پی تمیز کلادفلر پیدا نشد؛ لیست قبلی نگه داشته شد.", file=sys.stderr)
        keep_old_sub(out_dir, ("cf-ips.txt", "cf-ips.json"))

    # کانفیگ‌های تازهٔ کانال‌های رایگان تلگرامی: اول با xray تست، بعد در ساب
    try:
        tg_configs = tgchan.collect()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ خواندن کانال‌های تلگرامی خطا داد: {exc}", file=sys.stderr)
        tg_configs = []
    tg_passed = []
    if tg_configs:
        if xray_bin and os.path.exists(xray_bin):
            tg_passed = proxytest.test_uris(xray_bin, tg_configs, limit=len(tg_configs))
        else:
            tg_passed = tg_configs
        print(f"کانفیگ تلگرامی عبور کرد: {len(tg_passed):,} از {len(tg_configs):,}")
    if tg_passed:
        write_sub(out_dir, "healthy-tg", tg_passed)
        print(f"کانفیگ تلگرامی: {len(tg_passed):,} → {out_dir}/healthy-tg.txt")
    else:
        print("⚠️ کانفیگ تلگرامی سالمی پیدا نشد؛ فایل قبلی نگه داشته شد.", file=sys.stderr)
        keep_old_sub(out_dir, ("healthy-tg.txt", "healthy-tg-base64.txt"))

    # پروکسی‌های تازهٔ تلگرام (MTProto) که از نقطه‌های ایران وصل می‌شوند
    try:
        payload_proxy = mtproto.scan()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ تست پروکسی تلگرام خطا داد: {exc}", file=sys.stderr)
        payload_proxy = {"nodes": 8, "need": 2, "proxies": []}
    if payload_proxy.get("proxies"):
        with open(os.path.join(out_dir, "tg-proxies.json"), "w", encoding="utf-8") as handle:
            json.dump(payload_proxy, handle, ensure_ascii=False)
        print(f"پروکسی تلگرام: {len(payload_proxy['proxies']):,} → {out_dir}/tg-proxies.json")
    else:
        print("⚠️ پروکسی تلگرام سالمی پیدا نشد؛ فایل قبلی نگه داشته شد.", file=sys.stderr)
        keep_old_sub(out_dir, ("tg-proxies.json",))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ربات تلگرام ساب V2Ray")
    parser.add_argument("--max-minutes", type=int, default=0, help="بعد از این مدت تمیز خارج شو (۰ = بی‌نهایت)")
    parser.add_argument("--check", action="store_true", help="فقط منابع را تست کن")
    parser.add_argument("--refresh", metavar="DIR", help="همه را تست کن و ساب سالم را در این پوشه بنویس")
    args = parser.parse_args()

    if args.check:
        return check_sources()
    if args.refresh:
        return refresh(args.refresh)

    token = (os.environ.get("BOT_TOKEN") or "").strip()
    if not token:
        print("متغیر محیطی BOT_TOKEN تنظیم نشده است.", file=sys.stderr)
        return 2

    code = 0
    try:
        code = run(token, args.max_minutes)
    except KeyboardInterrupt:
        print("متوقف شد.")
    return code


if __name__ == "__main__":
    sys.exit(main())
