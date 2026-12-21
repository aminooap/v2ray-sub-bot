# -*- coding: utf-8 -*-
"""آی‌پی تمیز کلادفلر برای اینترنت ایران.

آی‌پی‌های کاندید از محدوده‌های کلادفلر (cloudflare.com/ips-v4) برداشته می‌شوند و از
۸ نقطهٔ ایران در check-host.net (تهران، اصفهان، شیراز، قم) با اتصال TCP به درگاه ۴۴۳
آزمایش می‌شوند. فقط آن‌هایی می‌مانند که از بیشتر نقطه‌ها جواب داده‌اند و سریع‌ترند.
"""

from __future__ import annotations

import ipaddress
import json
import random
import time
import urllib.parse
import urllib.request

RANGES_URL = "https://www.cloudflare.com/ips-v4"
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
USER_AGENT = "Mozilla/5.0 (compatible; v2ray-sub-bot/1.0)"
PORT = 443
PAUSE = 1.0  # ثانیه بین درخواست‌های check-host.net
POLL = 3.0  # ثانیه بین پرسیدن نتیجه‌ها
WAIT = 120  # بیشترین صبر برای نتیجه‌ها (ثانیه)

# محدوده‌هایی که برای «آی‌پی تمیز» بیشتر استفاده می‌شوند، وزن بیشتری می‌گیرند
POPULAR = (
    "104.16.", "104.17.", "104.18.", "104.19.", "104.20.", "104.21.", "104.22.",
    "104.23.", "104.24.", "104.25.", "104.26.", "104.27.", "172.64.", "172.65.",
    "172.66.", "172.67.", "162.158.", "162.159.",
)


def _get(url: str, timeout: int = 30):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "ignore"))


def cloudflare_ranges() -> list:
    request = urllib.request.Request(
        RANGES_URL, headers={"User-Agent": USER_AGENT, "Accept": "text/plain"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        text = response.read().decode("utf-8", "ignore")
    return [line.strip() for line in text.splitlines() if "/" in line]


def candidates(count: int) -> list:
    """چند آی‌پی پراکنده از محدوده‌های کلادفلر."""
    networks = []
    try:
        cidrs = cloudflare_ranges()
    except Exception:  # noqa: BLE001 - محدوده‌ها نرسید
        cidrs = []
    for cidr in cidrs:
        try:
            network = ipaddress.ip_network(cidr)
        except ValueError:
            continue
        weight = 4 if cidr.startswith(POPULAR) else 1
        networks.extend([network] * weight)
    if not networks:
        return []

    picked = []
    seen = set()
    guard = 0
    while len(picked) < count and guard < count * 20:
        guard += 1
        network = random.choice(networks)
        offset = random.randrange(1, network.num_addresses - 1)
        address = str(ipaddress.IPv4Address(int(network.network_address) + offset))
        if address in seen:
            continue
        seen.add(address)
        picked.append(address)
    return picked


def _submit(ip: str, nodes: list):
    query = urllib.parse.urlencode(
        [("host", f"{ip}:{PORT}"), ("max_nodes", len(nodes))]
        + [("node", node) for node in nodes]
    )
    try:
        data = _get(f"{CHECK_HOST}/check-tcp?{query}")
    except Exception:  # noqa: BLE001
        return None
    if not data.get("ok"):
        return None
    return str(data.get("request_id") or "") or None


def _result(request_id: str):
    try:
        return _get(f"{CHECK_HOST}/check-result/{request_id}")
    except Exception:  # noqa: BLE001
        return None


def scan(count: int = 40, nodes=IRAN_NODES, need: int = 0, pause: float = PAUSE, log=print) -> dict:
    """آی‌پی‌های تمیز: {"nodes": 8, "need": 6, "ips": [{"ip": ..., "ok": ..., "time": ...}]}."""
    nodes = list(nodes)
    need = need or max(1, (len(nodes) * 3 + 3) // 4)  # سه‌چهارم نقطه‌ها
    picked = candidates(count)
    if not picked:
        log("⚠️ محدوده‌های کلادفلر خوانده نشد.")
        return {"nodes": len(nodes), "need": need, "ips": []}

    pending = {}
    for index, ip in enumerate(picked, 1):
        request_id = _submit(ip, nodes)
        if request_id:
            pending[request_id] = ip
        if index % 10 == 0:
            log(f"  {index}/{len(picked)} فرستاده شد…")
        time.sleep(pause)

    log(f"درخواست‌ها فرستاده شد؛ منتظر نتیجهٔ {len(pending)} آی‌پی…")
    found = []
    deadline = time.time() + WAIT
    while pending and time.time() < deadline:
        for request_id in list(pending):
            data = _result(request_id)
            if not data or any(value is None for value in data.values()):
                continue
            ip = pending.pop(request_id)
            times = []
            for value in data.values():
                if not isinstance(value, list):
                    continue
                for item in value:
                    if isinstance(item, dict) and item.get("time") is not None:
                        times.append(float(item["time"]))
            if len(times) >= need:
                found.append(
                    {"ip": ip, "ok": len(times), "time": round(sum(times) / len(times), 3)}
                )
        if pending:
            time.sleep(POLL)

    found.sort(key=lambda item: (item["time"], -item["ok"]))
    log(f"آی‌پی تمیز: {len(found):,} از {len(picked):,} (از {need} نقطه به بالا)")
    return {"nodes": len(nodes), "need": need, "ips": found}
