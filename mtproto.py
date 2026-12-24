# -*- coding: utf-8 -*-
"""پروکسی‌های تازهٔ تلگرام (MTProto) از کانال‌های عمومی، تست‌شده از نقطه‌های ایران.

لینک‌های «t.me/proxy?server=...&port=...&secret=...» از صفحهٔ پیش‌نمایش کانال‌ها
بیرون کشیده می‌شوند و اتصال TCP هر کدام از ۸ نقطهٔ ایران در check-host.net سنجیده
می‌شود؛ آن‌هایی که وصل می‌شوند با پینگ (میلی‌ثانیه) در خروجی می‌مانند.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"
CHANNEL_URL = "https://t.me/s/{channel}"
CHECK_HOST = "https://check-host.net"
IRAN_NODES = [
    "ir1.node.check-host.net",
    "ir2.node.check-host.net",
    "ir3.node.check-host.net",
    "ir4.node.check-host.net",
    "ir5.node.check-host.net",
    "ir6.node.check-host.net",
    "ir7.node.check-host.net",
    "ir8.node.check-host.net",
]

# کانال‌هایی که پروکسی تلگرام می‌گذارند (بدون @)
CHANNELS = ["proxyfree", "outlineOpenKey"]

PROXY_LINK = re.compile(r"https?://t\.me/proxy\?(?:amp;)?([^\s\"'<>]+)")
PAUSE = 1.0  # ثانیه بین درخواست‌های check-host.net
POLL = 3.0  # ثانیه بین پرسیدن نتیجه‌ها
WAIT = 120  # بیشترین صبر برای نتیجه‌ها (ثانیه)


def _fetch(url: str, timeout: int = 45) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "ignore")


def parse_proxies(page: str) -> list:
    """پروکسی‌های یک صفحهٔ کانال: [{"server", "port", "secret", "link"}]."""
    found = []
    seen = set()
    for match in PROXY_LINK.finditer(page):
        query = html.unescape(match.group(1))
        params = {key: value[0] for key, value in urllib.parse.parse_qs(query).items()}
        server = (params.get("server") or "").strip()
        port = (params.get("port") or "").strip()
        secret = (params.get("secret") or "").strip()
        if not server or not port.isdigit() or not secret:
            continue
        key = (server, int(port), secret)
        if key in seen:
            continue
        seen.add(key)
        link = "https://t.me/proxy?" + urllib.parse.urlencode(
            {"server": server, "port": port, "secret": secret}
        )
        found.append({"server": server, "port": int(port), "secret": secret, "link": link})
    return found


def channel_proxies(channel: str) -> list:
    return parse_proxies(_fetch(CHANNEL_URL.format(channel=channel)))


def collect(limit: int = 60, channels=None, log=print) -> list:
    """پروکسی‌های تازه‌ترین پیام‌های کانال‌ها، بی‌تکراری."""
    channels = list(channels or CHANNELS)
    merged = []
    seen = set()
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(channels)))) as pool:
        results = list(pool.map(lambda name: _safe_channel(name, log), channels))
    for name, proxies in zip(channels, results):
        fresh = 0
        for proxy in proxies:
            key = (proxy["server"], proxy["port"], proxy["secret"])
            if key in seen:
                continue
            seen.add(key)
            merged.append(proxy)
            fresh += 1
        log(f"  {'✓' if proxies else '✗'} {name}: {fresh} پروکسی تازه")
        if len(merged) >= limit:
            break
    return merged[:limit]


def _safe_channel(channel: str, log) -> list:
    try:
        return channel_proxies(channel)
    except Exception as exc:  # noqa: BLE001 - کانال خوابید/پیش‌نمایش نداد
        log(f"  ⚠️ {channel}: {exc}")
        return []


def _get_json(url: str, timeout: int = 30):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "ignore"))


def _submit(target: str, nodes: list):
    query = urllib.parse.urlencode(
        [("host", target), ("max_nodes", len(nodes))] + [("node", node) for node in nodes]
    )
    try:
        data = _get_json(f"{CHECK_HOST}/check-tcp?{query}")
    except Exception:  # noqa: BLE001
        return None
    return str(data.get("request_id") or "") if data.get("ok") else None


def _result(request_id: str):
    try:
        return _get_json(f"{CHECK_HOST}/check-result/{request_id}")
    except Exception:  # noqa: BLE001
        return None


def ping(proxies: list, nodes=IRAN_NODES, need: int = 0, pause: float = PAUSE, log=print) -> list:
    """هر پروکسی را از نقطه‌های ایران وصل می‌کند: [{"server","port","secret","link","ok","time"}]."""
    nodes = list(nodes)
    need = need or max(1, len(nodes) // 3)
    pending = {}
    for index, proxy in enumerate(proxies, 1):
        request_id = _submit(f"{proxy['server']}:{proxy['port']}", nodes)
        if request_id:
            pending[request_id] = proxy
        if index % 10 == 0:
            log(f"  {index}/{len(proxies)} فرستاده شد…")
        time.sleep(pause)

    log(f"منتظر نتیجهٔ {len(pending)} پروکسی…")
    found = []
    deadline = time.time() + WAIT
    while pending and time.time() < deadline:
        for request_id in list(pending):
            data = _result(request_id)
            if not data or any(value is None for value in data.values()):
                continue
            proxy = pending.pop(request_id)
            times = []
            for value in data.values():
                if not isinstance(value, list):
                    continue
                for item in value:
                    if isinstance(item, dict) and item.get("time") is not None:
                        times.append(float(item["time"]))
            if len(times) >= need:
                item = dict(proxy)
                item["ok"] = len(times)
                item["time"] = round(sum(times) / len(times), 3)
                found.append(item)
        if pending:
            time.sleep(POLL)

    found.sort(key=lambda item: (item["time"], -item["ok"]))
    log(f"پروکسی متصل‌شونده: {len(found):,} از {len(proxies):,} (حداقل از {need} نقطه)")
    return found


def scan(limit: int = 40, log=print) -> dict:
    """جدیدترین پروکسی‌های تلگرام که از نقطه‌های ایران وصل می‌شوند."""
    nodes = list(IRAN_NODES)
    need = max(1, len(nodes) // 3)
    proxies = collect(limit=limit, log=log)
    if not proxies:
        log("⚠️ پروکسی تازه‌ای در کانال‌ها پیدا نشد.")
        return {"nodes": len(nodes), "need": need, "proxies": []}
    alive = ping(proxies, nodes=nodes, need=need, log=log)
    return {"nodes": len(nodes), "need": need, "proxies": alive}
