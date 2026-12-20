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
import json
import os
import re
import sys
import time
import uuid
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"
HTTP_TIMEOUT = 45

# ---------------------------------------------------------------------------
# منابع: هر مخزنی که فایل ساب (متن ساده یا base64) منتشر می‌کند را اینجا اضافه کن.
#   url : فایلی که ربات از آن کانفیگ می‌خواند (متن ساده یا base64، هر دو پشتیبانی می‌شود)
#   sub : لینکی که به کاربر داده می‌شود تا مستقیم در v2rayNG به‌عنوان Subscription اضافه کند
# ---------------------------------------------------------------------------
SOURCES = [
    {
        "repo": "mahdibland/V2RayAggregator",
        "url": "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/sub/sub_merge.txt",
        "sub": "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/sub/sub_merge_base64.txt",
    },
    {
        "repo": "MhdiTaheri/V2rayCollector",
        "url": "https://raw.githubusercontent.com/MhdiTaheri/V2rayCollector/main/sub/mix",
        "sub": "https://raw.githubusercontent.com/MhdiTaheri/V2rayCollector/main/sub/mixbase64",
    },
    {
        "repo": "Pawdroid/Free-servers",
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

START_TEXT = (
    "سلام 👋\n"
    "من تازه‌ترین کانفیگ‌های <b>V2Ray</b> را از مخازن گیت‌هاب جمع می‌کنم و همین‌جا برایت می‌فرستم.\n\n"
    "دکمهٔ زیر را بزن:"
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
        per_source.append((source["repo"], fresh))

    if not merged:
        raise RuntimeError("هیچ کانفیگی از منابع خوانده نشد")

    payload = {
        "configs": list(merged),
        "per_source": per_source,
        "errors": errors,
        "fetched_at": now,
    }
    _cache.update(at=now, payload=payload)
    return payload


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


def _multipart(fields: dict, file_field: str, filename: str, content: bytes):
    boundary = "----v2raysubbot" + uuid.uuid4().hex
    body = bytearray()
    for name, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode()
    )
    body.extend(b"Content-Type: text/plain; charset=utf-8\r\n\r\n")
    body.extend(content)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def send_document(token: str, chat_id, filename: str, content: bytes, caption: str, markup):
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if markup:
        fields["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    body, content_type = _multipart(fields, "document", filename, content)
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendDocument",
        data=body,
        headers={"User-Agent": USER_AGENT, "Content-Type": content_type},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")
        raise TelegramError("sendDocument", exc.code, raw[:300], {}) from exc
    if not data.get("ok"):
        raise TelegramError(
            "sendDocument",
            int(data.get("error_code") or 0),
            str(data.get("description") or ""),
            data.get("parameters") or {},
        )
    return data.get("result")


# ---------------------------------------------------------------------------
# متن‌ها و دکمه‌ها
# ---------------------------------------------------------------------------


def main_keyboard():
    return {"inline_keyboard": [[{"text": "📥 ساب جدید بگیر", "callback_data": "get"}]]}


def result_keyboard():
    return {"inline_keyboard": [[{"text": "🔄 بازخوانی و ساب تازه", "callback_data": "get"}]]}


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())


def result_caption(payload: dict) -> str:
    lines = [
        "✅ <b>ساب جدید آماده شد</b>",
        f"🗂 تعداد کانفیگ: <b>{len(payload['configs']):,}</b>",
        f"⏱ زمان دریافت: {stamp()}",
    ]
    if payload["per_source"]:
        lines.append("📦 منابع:")
        lines.extend(f"  • {html.escape(name)}: {count:,}" for name, count in payload["per_source"])
    if payload["errors"]:
        lines.append("⚠️ خوانده نشد: " + html.escape("، ".join(payload["errors"])))
    return "\n".join(lines)


def links_text() -> str:
    lines = ["➕ <b>ساب‌لینک‌های آماده</b>", "(v2rayNG → Subscriptions → ➕ → این لینک‌ها را اضافه کن)", ""]
    for source in SOURCES:
        lines.append(f"• {html.escape(source['repo'])}")
        lines.append(f"<code>{html.escape(source.get('sub') or source['url'])}</code>")
        lines.append("")
    return "\n".join(lines).rstrip()


def usage_text() -> str:
    return (
        "راهنما:\n"
        "/start یا /get — گرفتن تازه‌ترین ساب\n\n"
        "فایل دریافتی را در v2rayNG از مسیر Configs → Import from clipboard\n"
        "وارد کن، یا ساب‌لینک را در Subscriptions → ➕ اضافه کن."
    )


# ---------------------------------------------------------------------------
# پاسخ به پیام‌ها
# ---------------------------------------------------------------------------


def deliver(token: str, chat_id) -> None:
    tg(token, "sendChatAction", {"chat_id": chat_id, "action": "upload_document"})
    payload = collect()
    filename = time.strftime("v2ray-sub-%Y%m%d-%H%M.txt", time.gmtime())
    content = ("\n".join(payload["configs"]) + "\n").encode("utf-8")
    send_document(token, chat_id, filename, content, result_caption(payload), result_keyboard())
    tg(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": links_text(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": main_keyboard(),
        },
    )


def handle_update(token: str, update: dict) -> None:
    message = update.get("message") or update.get("edited_message")
    callback = update.get("callback_query")

    if callback:
        chat_id = (callback.get("message") or {}).get("chat", {}).get("id")
        tg(token, "answerCallbackQuery", {"callback_query_id": callback["id"], "text": "⏳ در حال گرفتن ساب…"})
        if chat_id is None:
            return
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

    if command in ("/start", "/help", "/menu"):
        tg(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": START_TEXT if command == "/start" else usage_text(),
                "parse_mode": "HTML",
                "reply_markup": main_keyboard(),
            },
        )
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
        tg(token, "sendMessage", {"chat_id": chat_id, "text": "برای گرفتن ساب، دکمه را بزن:", "reply_markup": main_keyboard()})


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


def main() -> int:
    parser = argparse.ArgumentParser(description="ربات تلگرام ساب V2Ray")
    parser.add_argument("--max-minutes", type=int, default=0, help="بعد از این مدت تمیز خارج شو (۰ = بی‌نهایت)")
    parser.add_argument("--check", action="store_true", help="فقط منابع را تست کن")
    args = parser.parse_args()

    if args.check:
        return check_sources()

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
