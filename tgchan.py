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

# کانال‌ها از فهرست مخزن MhdiTaheri/V2rayCollector_Py برداشته شده‌اند (بدون @).
# هر کدام را خواستی اضافه/کم کن؛ کانال‌های تازه را می‌شود در tg-channels.txt هم نوشت.
CHANNELS = [
    "v2line",
    "forwardv2ray",
    "inikotesla",
    "PrivateVPNs",
    "VlessConfig",
    "V2pedia",
    "v2rayNG_Matsuri",
    "proxystore11",
    "DirectVPN",
    "VmessProtocol",
    "OutlineVpnOfficial",
    "networknim",
    "beiten",
    "MsV2ray",
    "foxrayiran",
    "DailyV2RY",
    "yaney_01",
    "FreakConfig",
    "EliV2ray",
    "ServerNett",
    "v2rayng_fa2",
    "v2rayng_org",
    "V2rayNGvpni",
    "custom_14",
    "v2rayNG_VPNN",
    "v2ray_outlineir",
    "v2_vmess",
    "FreeVlessVpn",
    "vmess_vless_v2rayng",
    "freeland8",
    "vmessiran",
    "Outline_Vpn",
    "vmessq",
    "WeePeeN",
    "V2rayNG3",
    "ShadowsocksM",
    "shadowsocksshop",
    "v2rayan",
    "ShadowSocks_s",
    "napsternetv_config",
    "Easy_Free_VPN",
    "V2Ray_FreedomIran",
    "V2RAY_VMESS_free",
    "v2ray_for_free",
    "V2rayN_Free",
    "free4allVPN",
    "vpn_ocean",
    "configV2rayForFree",
    "FreeV2rays",
    "DigiV2ray",
    "v2rayNG_VPN",
    "freev2rayssr",
    "v2rayn_server",
    "Shadowlinkserverr",
    "iranvpnet",
    "vmess_iran",
    "mahsaamoon1",
    "V2RAY_NEW",
    "v2RayChannel",
    "configV2rayNG",
    "config_v2ray",
    "vpn_proxy_custom",
    "vpnmasi",
    "v2ray_custom",
    "VPNCUSTOMIZE",
    "HTTPCustomLand",
    "ViPVpn_v2ray",
    "FreeNet1500",
    "v2ray_ar",
    "beta_v2ray",
    "vip_vpn_2022",
    "FOX_VPN66",
    "VorTexIRN",
    "YtTe3la",
    "V2RayOxygen",
    "Network_442",
    "VPN_443",
    "v2rayng_v",
    "ultrasurf_12",
    "iSeqaro",
    "frev2rayng",
    "frev2ray",
    "Awlix_ir",
    "v2rayngvpn",
    "God_CONFIG",
    "Configforvpn01",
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


def _fetch(url: str, timeout: int = 25) -> str:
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
    """کانفیگ‌های تازه‌ترین پیام‌های همهٔ کانال‌ها، بی‌تکراری و از همهٔ کانال‌ها به‌طور مساوی."""
    channels = list(channels or channel_list())
    workers = min(12, max(1, len(channels)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda name: _safe_channel(name, log), channels))

    queues = []
    for name, configs in zip(channels, results):
        log(f"  {'✓' if configs else '✗'} {name}: {len(configs)} کانفیگ تازه")
        if configs:
            queues.append(configs)

    # از هر کانال به نوبت یکی بردار تا هیچ کانالی سهم کمتری نگیرد
    merged = []
    seen = set()
    cursor = [0] * len(queues)
    while len(merged) < limit:
        progressed = False
        for index, queue in enumerate(queues):
            while cursor[index] < len(queue):
                config = queue[cursor[index]]
                cursor[index] += 1
                if config in seen:
                    continue
                seen.add(config)
                merged.append(config)
                progressed = True
                break
            if len(merged) >= limit:
                break
        if not progressed:
            break
    return merged


def _safe_channel(channel: str, log) -> list:
    try:
        return channel_configs(channel)
    except Exception as exc:  # noqa: BLE001 - کانال خوابید/پیش‌نمایش نداد
        log(f"  ⚠️ {channel}: {exc}")
        return []
