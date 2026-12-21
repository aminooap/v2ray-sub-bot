# -*- coding: utf-8 -*-
"""کشورِ آی‌پی هر کانفیگ (برای جدا کردن سرورهای آمریکا).

آی‌پیِ سرورِ داخل کانفیگ پیدا می‌شود (نام دامنه اول به IP تبدیل می‌شود) و کشورش از
سرویس رایگان ip-api.com پرسیده می‌شود: هر درخواست تا ۱۰۰ IP و حداکثر ۱۵ درخواست در
دقیقه. پس فقط همان کانفیگ‌هایی که تست xray را رد کرده‌اند پرسیده می‌شوند و کار چند
ثانیه‌ای است.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BATCH_URL = "http://ip-api.com/batch?fields=status,countryCode,org,query"
BATCH_SIZE = 100
BATCH_PAUSE = 4.2  # ثانیه؛ سقف رایگانِ ip-api در حالت batch ۱۵ درخواست در دقیقه است
QUERY_TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"


def _resolve(host: str):
    try:
        infos = socket.getaddrinfo(host, 0, proto=socket.IPPROTO_TCP)
    except Exception:  # noqa: BLE001 - دامنهٔ بی‌جواب/فیلترشده
        return None
    for info in infos:
        address = info[4][0]
        if address:
            return address
    return None


def resolve_hosts(hosts, workers: int = 40, dns_timeout: float = 3.0) -> dict:
    """هر هاست را به IP تبدیل می‌کند؛ هاست بی‌پاسخ در خروجی نیست."""
    unique = list(dict.fromkeys(host for host in hosts if host))
    if not unique:
        return {}
    previous = socket.getdefaulttimeout()
    socket.setdefaulttimeout(dns_timeout)
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            addresses = list(pool.map(_resolve, unique))
    finally:
        socket.setdefaulttimeout(previous)
    return {host: ip for host, ip in zip(unique, addresses) if ip}


def lookup_ips(ips, pause: float = BATCH_PAUSE, log=print) -> dict:
    """کشور هر IP: {ip: {"country": "US", "org": "..."}}."""
    unique = list(dict.fromkeys(ip for ip in ips if ip))
    found: dict[str, dict] = {}
    for start in range(0, len(unique), BATCH_SIZE):
        chunk = unique[start : start + BATCH_SIZE]
        request = urllib.request.Request(
            BATCH_URL,
            data=json.dumps(chunk).encode("utf-8"),
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=QUERY_TIMEOUT) as response:
                rows = json.loads(response.read().decode("utf-8", "ignore"))
        except Exception as exc:  # noqa: BLE001 - سرویس خوابید یا محدود شد
            log(f"⚠️ پرس‌وجوی کشور ناموفق بود ({exc.__class__.__name__})؛ بقیه بررسی نشد.")
            break
        for row in rows or []:
            if row.get("status") != "success":
                continue
            ip = str(row.get("query") or "")
            if ip:
                found[ip] = {
                    "country": str(row.get("countryCode") or ""),
                    "org": str(row.get("org") or ""),
                }
        if start + BATCH_SIZE < len(unique):
            time.sleep(pause)
    return found


def country_details(configs, endpoint_of, workers: int = 40, pause: float = BATCH_PAUSE, log=print) -> dict:
    """برای هر کانفیگ: {"country": "US", "org": "Cloudflare, ..."}؛ بی‌پاسخ‌ها در خروجی نیستند."""
    hosts = {}
    for config in configs:
        point = endpoint_of(config)
        if point:
            hosts[config] = point[0]
    if not hosts:
        return {}

    resolved = resolve_hosts(hosts.values(), workers=workers)
    found = lookup_ips(resolved.values(), pause=pause, log=log)
    details = {}
    for config, host in hosts.items():
        info = found.get(resolved.get(host) or "")
        if info:
            details[config] = info
    return details
