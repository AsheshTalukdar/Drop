"""LAN IP detection and URL helpers."""
from __future__ import annotations

import ipaddress
import socket


def _primary_ip() -> str | None:
    # UDP "connect" picks the outgoing interface; no packet is sent.
    for target in ("10.255.255.255", "192.168.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 1))
                ip = s.getsockname()[0]
                if not ip.startswith("127.") and ip != "0.0.0.0":
                    return ip
        except OSError:
            continue
    return None


def lan_ips() -> list[str]:
    """All IPv4 addresses of this machine that other devices could reach, best first."""
    ips: list[str] = []
    primary = _primary_ip()
    if primary:
        ips.append(primary)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    def usable(ip):
        a = ipaddress.ip_address(ip)
        return not (a.is_loopback or a.is_link_local or a.is_unspecified)

    good = [ip for ip in ips if usable(ip)]
    # private ranges first (192.168 / 10 / 172.16), primary stays first
    good.sort(key=lambda ip: (ip != primary, not ipaddress.ip_address(ip).is_private))
    return good or ["127.0.0.1"]


def local_name() -> str:
    """'<pc-name>.local' if the PC name is a valid network name (Windows 10+ answers it via mDNS)."""
    import re
    name = socket.gethostname().strip().lower()
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", name) and not name.isdigit():
        return name + ".local"
    return ""


def local_addresses() -> set[str]:
    return {"127.0.0.1", "::1", "::ffff:127.0.0.1", *lan_ips()}


def make_url(ip: str, port: int, key: str | None = None) -> str:
    host = f"[{ip}]" if ":" in ip else ip
    base = f"http://{host}:{port}/"
    return f"{base}?k={key}" if key else base
