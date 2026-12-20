# -*- coding: utf-8 -*-
"""تست زنده بودن کانفیگ‌های V2Ray با اتصال TCP به «هاست:پورت» هر کانفیگ.

بدون xray و بدون وابستگی بیرونی: فقط می‌گوید سرور روی همان پورت جواب می‌دهد یا نه
(یعنی سرور خاموش/فیلترشده حذف می‌شود). کلید و مشخصات پروتکل بررسی نمی‌شود.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re

HOST_PORT = re.compile(r"@\[?([^\]@/?#\s]+)\]?:(\d{1,5})")


def decode_base64(text: str):
    """متن base64 را باز می‌کند؛ اگر نشد None."""
    compact = re.sub(r"\s+", "", text)
    if not compact:
        return None
    padded = compact + "=" * (-len(compact) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return decoder(padded).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
    return None


def endpoint_of(uri: str):
    """(host, port) یک کانفیگ، یا None اگر قابل تشخیص نبود."""
    if not uri or "://" not in uri:
        return None
    body = uri.split("#", 1)[0].strip()

    if body.startswith("vmess://"):
        payload = decode_base64(body[len("vmess://") :].split("?", 1)[0])
        if not payload:
            return None
        try:
            data = json.loads(payload)
        except ValueError:
            return None
        host = str(data.get("add") or "").strip()
        try:
            port = int(data.get("port") or 0)
        except (TypeError, ValueError):
            return None
        return (host, port) if host and 0 < port < 65536 else None

    if body.startswith("ssr://"):
        payload = decode_base64(body[len("ssr://") :])
        if not payload:
            return None
        parts = payload.split(":", 5)
        if len(parts) < 2:
            return None
        try:
            port = int(parts[1])
        except ValueError:
            return None
        return (parts[0], port) if parts[0] and 0 < port < 65536 else None

    if body.startswith("ss://") and "@" not in body:
        payload = decode_base64(body[len("ss://") :].split("?", 1)[0])
        match = HOST_PORT.search(payload or "")
        return (match.group(1), int(match.group(2))) if match else None

    match = HOST_PORT.search(body)
    return (match.group(1), int(match.group(2))) if match else None


async def _probe(host: str, port: int, timeout: float, semaphore: asyncio.Semaphore) -> bool:
    async with semaphore:
        writer = None
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=timeout
            )
            return True
        except Exception:  # noqa: BLE001 - هر خطایی یعنی جواب نداد
            return False
        finally:
            if writer is not None:
                try:
                    writer.close()
                except Exception:  # noqa: BLE001
                    pass


async def _probe_all(endpoints, concurrency: int, timeout: float):
    semaphore = asyncio.Semaphore(max(1, concurrency))
    results = await asyncio.gather(
        *(_probe(host, port, timeout, semaphore) for host, port in endpoints)
    )
    return {endpoint for endpoint, alive in zip(endpoints, results) if alive}


def check_endpoints(endpoints, concurrency: int = 250, timeout: float = 3.0):
    """اندپوینت‌های تکراری یکی می‌شوند؛ خروجی: مجموعهٔ (host, port)هایی که جواب دادند."""
    unique = [endpoint for endpoint in dict.fromkeys(endpoints) if endpoint]
    if not unique:
        return set()
    return asyncio.run(_probe_all(unique, concurrency, timeout))
