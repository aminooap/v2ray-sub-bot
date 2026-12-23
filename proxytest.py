# -*- coding: utf-8 -*-
"""تست واقعی کانفیگ‌های V2Ray: از داخل هر کانفیگ یک درخواست HTTP می‌فرستد.

برای هر دستهٔ ۶۰ تایی، یک پروسهٔ xray بالا می‌آید که برای هر کانفیگ یک inbound از نوع socks
روی پورت جداگانه دارد و با routing به outbound همان کانفیگ وصل می‌شود. بعد از هر پورت یک
GET http://cp.cloudflare.com/generate_204 زده می‌شود؛ اگر ۲۰۴/۲۰۰ برگردد، یعنی ترافیک عبور کرد.
برای سرعت، ۳ پروسهٔ xray هم‌زمان (هر کدام با بستهٔ پورت جداگانه) کار می‌کنند.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

BASE_PORT = 21000
PORT_STEP = 1000  # هر پروسهٔ xray یک بستهٔ پورت جداگانه دارد
WORKERS = 3  # چند پروسهٔ xray هم‌زمان (۳ برابر سریع‌تر)
MAX_TIME = 4.0  # ثانیه؛ کانفیگی که دیرتر جواب دهد کنار می‌رود («پینگ می‌دهد ولی کار نمی‌کند»)
ALLOWED_NETWORKS = {"tcp", "ws", "grpc", "http", "h2", "httpupgrade"}

TEST_HOST = "cp.cloudflare.com"
TEST_PATH = "/generate_204"


# ---------------------------------------------------------------------------
# تبدیل URI به outbound قابل استفاده در xray
# ---------------------------------------------------------------------------


def _decode_base64(text: str):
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


def _split_host_port(text: str):
    userinfo, sep, hostport = text.rpartition("@")
    if not sep:
        return None, None, None
    if hostport.startswith("["):
        host, _, rest = hostport.partition("]")
        host = host.lstrip("[")
        port = rest.lstrip(":")
    else:
        host, _, port = hostport.rpartition(":")
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None, None, None
    if not host or not 0 < port < 65536:
        return None, None, None
    return userinfo, host, port


def _tls_settings(server_name: str, opts: dict) -> dict:
    settings = {"serverName": server_name, "allowInsecure": True}
    if opts.get("fp"):
        settings["fingerprint"] = opts["fp"]
    if opts.get("alpn"):
        settings["alpn"] = [part for part in opts["alpn"].split(",") if part]
    return settings


def _stream_settings(opts: dict, default_host: str):
    network = (opts.get("type") or opts.get("net") or "tcp").lower()
    if network == "h2":
        network = "http"
    if network not in ALLOWED_NETWORKS:
        return None

    security = (opts.get("security") or opts.get("tls") or "none").lower()
    if security in ("xtls", "tls"):
        security = "tls"
    if security not in ("tls", "reality"):
        security = "none"

    server_name = opts.get("sni") or opts.get("host") or default_host
    stream = {"network": network, "security": security}

    if security == "tls":
        stream["tlsSettings"] = _tls_settings(server_name, opts)
    elif security == "reality":
        stream["realitySettings"] = {
            "serverName": server_name,
            "fingerprint": opts.get("fp") or "chrome",
            "publicKey": opts.get("pbk") or "",
            "shortId": opts.get("sid") or "",
            "spiderX": opts.get("spx") or "",
        }

    if network == "ws":
        stream["wsSettings"] = {
            "path": opts.get("path") or "/",
            "headers": {"Host": opts.get("host") or server_name},
        }
    elif network == "grpc":
        stream["grpcSettings"] = {"serviceName": opts.get("serviceName") or opts.get("path") or ""}
    elif network == "http":
        stream["httpSettings"] = {
            "path": opts.get("path") or "/",
            "host": [opts.get("host") or server_name],
        }
    elif network == "httpupgrade":
        stream["httpupgradeSettings"] = {
            "path": opts.get("path") or "/",
            "host": opts.get("host") or server_name,
        }
    elif network == "tcp" and (opts.get("headerType") or "").lower() == "http":
        stream["tcpSettings"] = {
            "header": {
                "type": "http",
                "request": {
                    "path": [opts.get("path") or "/"],
                    "headers": {"Host": [opts.get("host") or server_name]},
                },
            }
        }
    return stream


def _vmess_outbound(data: dict):
    def get(key: str, default=""):
        value = data.get(key)
        return default if value is None else value

    host = str(get("add")).strip()
    try:
        port = int(get("port", 0))
        alter_id = int(get("aid", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not host or not 0 < port < 65536:
        return None

    opts = {
        "type": str(get("net", "tcp")),
        "security": str(get("tls", "") or "none"),
        "sni": str(get("sni", "")),
        "host": str(get("host", "")),
        "path": str(get("path", "")),
        "fp": str(get("fp", "")),
        "alpn": str(get("alpn", "")),
        "headerType": str(get("type", "")),
        "serviceName": str(get("path", "")),
    }
    stream = _stream_settings(opts, host)
    if stream is None:
        return None
    return {
        "protocol": "vmess",
        "settings": {
            "vnext": [
                {
                    "address": host,
                    "port": port,
                    "users": [
                        {
                            "id": str(get("id")),
                            "alterId": alter_id,
                            "security": str(get("scy") or "auto"),
                        }
                    ],
                }
            ]
        },
        "streamSettings": stream,
    }


def outbound_from_uri(uri: str):
    """کانفیگ را به outbound xray تبدیل می‌کند؛ None یعنی قابل تست نیست."""
    uri = uri.strip()
    if "://" not in uri:
        return None
    scheme, _, rest = uri.partition("://")
    scheme = scheme.lower()
    rest = rest.split("#", 1)[0]
    query = ""
    if "?" in rest:
        rest, query = rest.split("?", 1)
    opts = {key: value[0] for key, value in urllib.parse.parse_qs(query, keep_blank_values=True).items()}

    if scheme == "vmess":
        payload = _decode_base64(rest)
        if not payload:
            return None
        try:
            data = json.loads(payload)
        except ValueError:
            return None
        return _vmess_outbound(data) if isinstance(data, dict) else None

    if scheme == "vless":
        userinfo, host, port = _split_host_port(rest)
        if not host:
            return None
        stream = _stream_settings(opts, host)
        if stream is None:
            return None
        user = {"id": userinfo, "encryption": opts.get("encryption") or "none"}
        if opts.get("flow"):
            user["flow"] = opts["flow"]
        return {
            "protocol": "vless",
            "settings": {"vnext": [{"address": host, "port": port, "users": [user]}]},
            "streamSettings": stream,
        }

    if scheme == "trojan":
        userinfo, host, port = _split_host_port(rest)
        if not host:
            return None
        if not opts.get("security"):
            opts["security"] = "tls"
        stream = _stream_settings(opts, host)
        if stream is None:
            return None
        return {
            "protocol": "trojan",
            "settings": {
                "servers": [
                    {"address": host, "port": port, "password": urllib.parse.unquote(userinfo)}
                ]
            },
            "streamSettings": stream,
        }

    if scheme == "ss":
        if opts.get("plugin"):
            return None
        if "@" in rest:
            userinfo, _, hostport = rest.rpartition("@")
            credentials = _decode_base64(userinfo) or ""
            host, _, port = _split_host_port("x@" + hostport)
        else:
            decoded = _decode_base64(rest) or ""
            credentials, _, hostport = decoded.rpartition("@")
            host, _, port = _split_host_port("x@" + hostport)
        if not host or ":" not in credentials:
            return None
        method, _, password = credentials.partition(":")
        return {
            "protocol": "shadowsocks",
            "settings": {
                "servers": [
                    {"address": host, "port": port, "method": method, "password": password}
                ]
            },
            "streamSettings": {"network": "tcp"},
        }

    return None


# ---------------------------------------------------------------------------
# اجرای xray و تست ترافیک
# ---------------------------------------------------------------------------


def _build_config(outbounds: list, base_port: int = BASE_PORT) -> dict:
    inbounds = []
    outbounds_tagged = []
    rules = []
    for index, outbound in enumerate(outbounds):
        port = base_port + index
        inbounds.append(
            {
                "tag": f"in{index}",
                "listen": "127.0.0.1",
                "port": port,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
            }
        )
        tagged = dict(outbound)
        tagged["tag"] = f"out{index}"
        outbounds_tagged.append(tagged)
        rules.append({"type": "field", "inboundTag": [f"in{index}"], "outboundTag": f"out{index}"})
    outbounds_tagged.append({"protocol": "freedom", "tag": "direct"})
    return {
        "log": {"loglevel": "error"},
        "inbounds": inbounds,
        "outbounds": outbounds_tagged,
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }


async def _socks_request(port: int, timeout: float):
    """زمان پاسخ درخواست HTTP از داخل تونل (ثانیه)؛ None یعنی عبور نکرد."""
    started = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port), timeout=timeout
        )
        writer.write(b"\x05\x01\x00")
        await writer.drain()
        if await asyncio.wait_for(reader.readexactly(2), timeout=timeout) != b"\x05\x00":
            return None

        host = TEST_HOST.encode()
        writer.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
        await writer.drain()

        head = await asyncio.wait_for(reader.readexactly(4), timeout=timeout)
        if head[1] != 0:
            return None
        address_type = head[3]
        if address_type == 1:
            await reader.readexactly(4)
        elif address_type == 3:
            length = (await reader.readexactly(1))[0]
            await reader.readexactly(length)
        elif address_type == 4:
            await reader.readexactly(16)
        await reader.readexactly(2)

        writer.write(
            (
                f"GET {TEST_PATH} HTTP/1.1\r\n"
                f"Host: {TEST_HOST}\r\n"
                "User-Agent: Mozilla/5.0\r\nConnection: close\r\n\r\n"
            ).encode()
        )
        await writer.drain()

        response = await asyncio.wait_for(reader.read(512), timeout=timeout)
        status_line = response.split(b"\r\n", 1)[0]
        if b" 204" in status_line or b" 200" in status_line:
            return time.monotonic() - started
        return None
    except Exception:  # noqa: BLE001
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass


async def _probe_ports(count: int, timeout: float, base_port: int = BASE_PORT):
    return await asyncio.gather(
        *(_socks_request(base_port + i, timeout) for i in range(count))
    )


def _wait_port(port: int, seconds: float = 5.0) -> bool:
    """صبر تا xray روی اولین پورت گوش دهد؛ وگرنه تست بی‌دلیل خراب می‌شود."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def _run_batch(
    xray_bin: str,
    uris: list,
    outbounds: list,
    timeout: float,
    base_port: int = BASE_PORT,
    depth: int = 0,
):
    config = _build_config(outbounds, base_port)
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    try:
        json.dump(config, handle)
        handle.close()
        process = subprocess.Popen(
            [xray_bin, "run", "-c", handle.name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            time.sleep(0.5)  # فرصت بالا آمدن xray
            if process.poll() is not None:
                # کانفیگ نامعتبر؛ دسته را نصف می‌کنیم تا خراب‌ها جدا شوند
                if len(uris) > 1 and depth < 4:
                    middle = len(uris) // 2
                    return _run_batch(
                        xray_bin, uris[:middle], outbounds[:middle], timeout, base_port, depth + 1
                    ) + _run_batch(
                        xray_bin, uris[middle:], outbounds[middle:], timeout, base_port, depth + 1
                    )
                return []
            if not _wait_port(base_port):
                print(f"⚠️ xray روی پورت {base_port} بالا نیامد.", flush=True)
                return []
            results = asyncio.run(_probe_ports(len(outbounds), timeout, base_port))
            return [
                uri
                for uri, spent in zip(uris, results)
                if spent is not None and spent <= MAX_TIME
            ]
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def test_uris(
    xray_bin: str,
    uris: list,
    batch_size: int = 60,
    timeout: float = 8.0,
    limit: int = 4000,
    workers: int = WORKERS,
    confirm: bool = True,
):
    """کانفیگ‌هایی که ترافیک واقعی را عبور می‌دهند (چند پروسهٔ xray هم‌زمان).

    هر کانفیگ باید سریع (زیر MAX_TIME) جواب دهد و اگر confirm باشد، بار دوم هم
    تست می‌شود تا ناپایدارها («پینگ می‌دهد ولی کار نمی‌کند») کنار بروند.
    """
    candidates = uris[:limit]
    total = len(candidates)
    passed = []
    skipped = [0]
    done = [0]
    lock = threading.Lock()

    chunks = [[] for _ in range(max(1, workers))]
    for index, uri in enumerate(candidates):
        chunks[index % len(chunks)].append(uri)

    print(
        f"تست ترافیک با xray روی {total:,} کانفیگ "
        f"(دسته‌های {batch_size} تایی، {len(chunks)} پروسهٔ هم‌زمان)…",
        flush=True,
    )

    def work(worker: int) -> list:
        base_port = BASE_PORT + worker * PORT_STEP
        found = []
        chunk = chunks[worker]
        for start in range(0, len(chunk), batch_size):
            part = chunk[start : start + batch_size]
            outbounds = []
            usable = []
            for uri in part:
                outbound = outbound_from_uri(uri)
                if outbound is None:
                    with lock:
                        skipped[0] += 1
                    continue
                outbounds.append(outbound)
                usable.append(uri)
            if outbounds:
                found.extend(_run_batch(xray_bin, usable, outbounds, timeout, base_port))
            with lock:
                done[0] += len(part)
                print(f"  {done[0]:,}/{total:,} — عبور کرد: {len(passed) + len(found):,}", flush=True)
        return found

    with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        for result in pool.map(work, range(len(chunks))):
            passed.extend(result)

    if skipped[0]:
        print(f"قابل تست نبود (هیستریا/tuic/ssr/پلاگین/شبکهٔ پشتیبانی‌نشده): {skipped[0]:,}")

    if confirm and passed:
        print(f"تست دوبارهٔ {len(passed):,} کانفیگ عبورکرده تا ناپایدارها کنار بروند…", flush=True)
        passed = test_uris(
            xray_bin,
            passed,
            batch_size=batch_size,
            timeout=timeout,
            limit=len(passed),
            workers=workers,
            confirm=False,
        )
    return passed
