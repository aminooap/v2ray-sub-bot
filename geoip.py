# -*- coding: utf-8 -*-
"""کشورِ آی‌پی هر کانفیگ (برای جدا کردن سرورهای آمریکا).

دو راه دارد و هر دو رایگان و بدون کلید هستند:
۱) پایگاه‌دادهٔ GeoLite2 Country (فایل CSV مخزن sapics/ip-location-db) که یک بار
   دانلود و در حافظه خوانده می‌شود — بی‌سقف و بدون محدودیت درخواست.
۲) سرویس ip-api.com (batch، تا ۱۰۰ IP در هر درخواست) برای IPهایی که در
   پایگاه‌داده نبودند (مثلاً IPv6) یا اگر دانلود پایگاه‌داده نشد.
"""

from __future__ import annotations

import bisect
import json
import socket
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DB_URL = (
    "https://raw.githubusercontent.com/sapics/ip-location-db/main/"
    "geolite2-country/geolite2-country-ipv4.csv"
)
DB_TIMEOUT = 180

BATCH_URL = "http://ip-api.com/batch?fields=status,countryCode,query"
BATCH_SIZE = 100
BATCH_PAUSE = 4.2  # ثانیه؛ سقف رایگانِ ip-api در حالت batch ۱۵ درخواست در دقیقه است
QUERY_TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"

_db = {"loaded": False, "starts": [], "ends": [], "codes": []}


# ---------------------------------------------------------------------------
# پایگاه‌دادهٔ محلی (GeoLite2 Country)
# ---------------------------------------------------------------------------


def _to_int(ip: str) -> int:
    first, second, third, fourth = ip.split(".")
    return (int(first) << 24) + (int(second) << 16) + (int(third) << 8) + int(fourth)


def _load_db(log=print) -> bool:
    if _db["loaded"]:
        return bool(_db["starts"])
    _db["loaded"] = True

    request = urllib.request.Request(DB_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=DB_TIMEOUT) as response:
            text = response.read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001 - پایگاه‌داده نرسید
        log(f"⚠️ دانلود پایگاه‌دادهٔ کشور ناموفق بود: {exc}")
        return False

    starts = []
    ends = []
    codes = []
    for line in text.splitlines():
        parts = line.split(",")
        if len(parts) != 3:
            continue
        try:
            starts.append(_to_int(parts[0]))
            ends.append(_to_int(parts[1]))
        except ValueError:
            continue
        codes.append(sys.intern(parts[2]))
    if not starts:
        log("⚠️ پایگاه‌دادهٔ کشور خالی بود.")
        return False

    _db.update(starts=starts, ends=ends, codes=codes)
    log(f"پایگاه‌دادهٔ کشور بارگذاری شد: {len(starts):,} بازه")
    return True


def _from_db(ip: str):
    if not _db["starts"]:
        return None
    try:
        value = _to_int(ip)
    except ValueError:  # IPv6 یا چیز عجیب
        return None
    index = bisect.bisect_right(_db["starts"], value) - 1
    if index >= 0 and value <= _db["ends"][index]:
        return _db["codes"][index]
    return None


# ---------------------------------------------------------------------------
# ip-api.com (ذخیره برای وقتی پایگاه‌داده جواب نداد)
# ---------------------------------------------------------------------------


def lookup_ips(ips, pause: float = BATCH_PAUSE, log=print) -> dict:
    """کشور هر IP از ip-api.com: {ip: "US"}."""
    unique = list(dict.fromkeys(ip for ip in ips if ip))
    found: dict[str, str] = {}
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
            log(f"⚠️ پرس‌وجوی ip-api ناموفق بود: {exc}")
            break
        for row in rows or []:
            if row.get("status") != "success":
                continue
            ip = str(row.get("query") or "")
            code = str(row.get("countryCode") or "")
            if ip and code:
                found[ip] = code
        if start + BATCH_SIZE < len(unique):
            time.sleep(pause)
    return found


# ---------------------------------------------------------------------------
# تبدیل هاست به کشور
# ---------------------------------------------------------------------------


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


def countries_of(ips, log=print, use_api: bool = True) -> dict:
    """کشور هر IP: اول پایگاه‌دادهٔ محلی، بعد ip-api برای باقی‌مانده‌ها."""
    unique = list(dict.fromkeys(ip for ip in ips if ip))
    if not unique:
        return {}

    codes: dict[str, str] = {}
    if _load_db(log=log):
        for ip in unique:
            code = _from_db(ip)
            if code:
                codes[ip] = code

    missing = [ip for ip in unique if ip not in codes]
    if missing and use_api:
        codes.update(lookup_ips(missing, log=log))
    return codes


def country_details(configs, endpoint_of, workers: int = 40, log=print) -> dict:
    """برای هر کانفیگ: {"country": "US"}؛ کانفیگ بی‌پاسخ در خروجی نیست."""
    hosts = {}
    for config in configs:
        point = endpoint_of(config)
        if point:
            hosts[config] = point[0]
    if not hosts:
        return {}

    resolved = resolve_hosts(hosts.values(), workers=workers)
    codes = countries_of(resolved.values(), log=log)

    details = {}
    for config, host in hosts.items():
        code = codes.get(resolved.get(host) or "")
        if code:
            details[config] = {"country": code}
    return details
