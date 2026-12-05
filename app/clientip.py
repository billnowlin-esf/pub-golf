"""Resolve the real client IP without trusting spoofable headers.

uvicorn runs with --no-proxy-headers, so scope["client"] is the real socket
peer. X-Forwarded-For is only consulted when that peer is inside
TRUSTED_PROXIES. The header is then read right to left, skipping trusted
hops, and the first untrusted address is the client. Entries a client puts at
the left of the header are never reached.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence


def _parse(ip: str):
    try:
        return ipaddress.ip_address(ip.strip())
    except ValueError:
        return None


def _trusted(addr, proxies: Sequence) -> bool:
    return any(addr in net for net in proxies)


def resolve_client_ip(peer: str | None, forwarded_for: str | None, proxies: Sequence) -> str:
    peer_addr = _parse(peer or "")
    if peer_addr is None:
        return peer or "unknown"
    if not proxies or not _trusted(peer_addr, proxies) or not forwarded_for:
        return str(peer_addr)
    for hop in reversed(forwarded_for.split(",")):
        addr = _parse(hop)
        if addr is None:
            break  # malformed chain: stop and fall back to the last trusted hop
        if not _trusted(addr, proxies):
            return str(addr)
        peer_addr = addr
    return str(peer_addr)
