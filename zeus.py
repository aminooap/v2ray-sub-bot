# -*- coding: utf-8 -*-
"""نصب پنل زئوس (panel-zeus/Z-E-U-S) روی اکانت کلادفلر کاربر.

با API کلودفلر و فقط با توکن خود کاربر انجام می‌شود:
۱) توکن را می‌سنجد و اکانت‌ها را می‌گیرد (GET /accounts)
۲) دیتابیس D1 به نام zeus-panel می‌سازد (یا همان قبلی را برمی‌دارد)
۳) Source.js را از گیت‌هاب می‌گیرد و به‌عنوان ورکر آپلود می‌کند با بایند DB
۴) مسیر workers.dev را روشن می‌کند و آدرس پنل را برمی‌گرداند
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid

API = "https://api.cloudflare.com/client/v4"
REPO = "panel-zeus/Z-E-U-S"
SOURCE_URL = f"https://raw.githubusercontent.com/{REPO}/main/Source.js"
SCRIPT_NAME = "zeus-panel"
DB_NAME = "zeus-panel"
COMPAT_DATE = "2024-09-23"
USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"

_cache = {"code": "", "at": 0.0}


class CloudflareError(Exception):
    pass


def _request(method: str, path: str, token: str, payload=None, raw=None, content_type=None, timeout=120):
    headers = {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}
    body = None
    if raw is not None:
        body = raw
        headers["Content-Type"] = content_type or "application/octet-stream"
    elif payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"{API}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "ignore")
        message = text[:200]
        try:
            parsed = json.loads(text)
            errors = parsed.get("errors") or []
            if errors:
                message = "؛ ".join(
                    f"{item.get('message')} ({item.get('code')})" for item in errors
                )
            elif parsed.get("error"):
                message = str(parsed["error"])
            elif parsed.get("message"):
                message = str(parsed["message"])
        except ValueError:
            pass
        raise CloudflareError(f"HTTP {exc.code}: {message}") from exc
    except Exception as exc:  # noqa: BLE001
        raise CloudflareError(f"اتصال به کلودفلر برقرار نشد ({exc.__class__.__name__})") from exc

    try:
        return json.loads(text)
    except ValueError:
        return {"result": text, "success": True}


def accounts(token: str) -> list:
    data = _request("GET", "/accounts?per_page=50", token)
    return data.get("result") or []


def ensure_database(token: str, account_id: str, name: str = DB_NAME) -> str:
    data = _request("GET", f"/accounts/{account_id}/d1/database?per_page=100", token)
    for item in data.get("result") or []:
        if item.get("name") == name:
            return str(item.get("uuid") or "")
    created = _request("POST", f"/accounts/{account_id}/d1/database", token, {"name": name})
    result = created.get("result") or {}
    database_id = str(result.get("uuid") or result.get("database_id") or "")
    if not database_id:
        raise CloudflareError("ساختن دیتابیس D1 جواب نداد")
    return database_id


def source_code() -> str:
    """کد ورکر از گیت‌هاب؛ یک ساعت در حافظه می‌ماند."""
    now = time.time()
    if _cache["code"] and now - _cache["at"] < 3600:
        return _cache["code"]
    request = urllib.request.Request(SOURCE_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            code = response.read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001
        raise CloudflareError(f"گرفتن کد از گیت‌هاب نشد ({exc.__class__.__name__})") from exc
    if "export default" not in code:
        raise CloudflareError("فایل Source.js از گیت‌هاب درست نبود")
    _cache.update(code=code, at=now)
    return code


def _multipart(fields: list, files: list):
    boundary = "----zeus" + uuid.uuid4().hex
    parts = []
    for name, value, content_type in fields:
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(f'Content-Disposition: form-data; name="{name}"\r\n'.encode())
        parts.append(f"Content-Type: {content_type}\r\n\r\n".encode())
        parts.append(value.encode("utf-8") if isinstance(value, str) else value)
        parts.append(b"\r\n")
    for name, filename, content, content_type in files:
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        )
        parts.append(f"Content-Type: {content_type}\r\n\r\n".encode())
        parts.append(content.encode("utf-8") if isinstance(content, str) else content)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload_worker(token: str, account_id: str, code: str, database_id: str, name: str = SCRIPT_NAME) -> None:
    metadata = {
        "main_module": "Source.js",
        "compatibility_date": COMPAT_DATE,
        "bindings": [{"type": "d1", "name": "DB", "id": database_id}],
    }
    body, content_type = _multipart(
        [("metadata", json.dumps(metadata), "application/json")],
        [("Source.js", "Source.js", code, "application/javascript+module")],
    )
    data = _request(
        "PUT",
        f"/accounts/{account_id}/workers/scripts/{name}",
        token,
        raw=body,
        content_type=content_type,
        timeout=180,
    )
    if not data.get("success", True):
        raise CloudflareError("آپلود ورکر جواب نداد")


def enable_route(token: str, account_id: str, name: str = SCRIPT_NAME) -> None:
    _request(
        "POST",
        f"/accounts/{account_id}/workers/scripts/{name}/subdomain",
        token,
        {"enabled": True},
    )


def subdomain(token: str, account_id: str) -> str:
    try:
        data = _request("GET", f"/accounts/{account_id}/workers/subdomain", token)
        value = str((data.get("result") or {}).get("subdomain") or "").strip()
        if value:
            return value
    except CloudflareError:
        pass
    for _ in range(5):  # اگر حساب هنوز زیردامنهٔ workers.dev ندارد
        candidate = "zeus" + uuid.uuid4().hex[:8]
        try:
            data = _request(
                "PUT", f"/accounts/{account_id}/workers/subdomain", token, {"subdomain": candidate}
            )
            value = str((data.get("result") or {}).get("subdomain") or "").strip()
            if value:
                return value
        except CloudflareError:
            continue
    return ""


def install(token: str, account_id: str = "", log=print) -> dict:
    token = (token or "").strip()
    if not token:
        raise CloudflareError("توکن خالی است")

    found = accounts(token)
    if not found:
        raise CloudflareError("با این توکن هیچ اکانتی پیدا نشد (دسترسی Account Settings: Read را چک کن)")

    account = found[0]
    if account_id:
        for item in found:
            if item.get("id") == account_id:
                account = item
                break
    account_id = str(account.get("id") or "")
    log(f"اکانت: {account.get('name')}")

    database_id = ensure_database(token, account_id)
    log(f"دیتابیس D1 آماده شد: {DB_NAME}")

    code = source_code()
    upload_worker(token, account_id, code, database_id)
    log("ورکر آپلود شد")

    enable_route(token, account_id)
    zone = subdomain(token, account_id)
    url = f"https://{SCRIPT_NAME}.{zone}.workers.dev" if zone else ""
    return {
        "account": str(account.get("name") or ""),
        "account_id": account_id,
        "database": DB_NAME,
        "script": SCRIPT_NAME,
        "url": url,
        "accounts": found,
    }
