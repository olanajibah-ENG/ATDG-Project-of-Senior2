"""F6 Spec 03 — Minimal asyncio HTTP CONNECT proxy.

Accepts inbound TCP connections and handles HTTP CONNECT requests only.
Enforces an L3 ACL:
  - Ports 80 and 443 only (blocked_port).
  - Resolves every target hostname with socket.getaddrinfo.
  - Rejects if any resolved IP falls in BLOCKED_RANGES (blocked_address).
  - Rejects unresolvable hostnames (resolution_failed).
  - Rejects malformed CONNECT lines (invalid_connect_line).
  - Rejects non-CONNECT methods with 405.

No third-party dependencies — standard library only:
  asyncio, ipaddress, json, logging, os, re, socket, sys

BLOCKED_RANGES mirrors frontend_runner/guard.py BLOCKED_RANGES exactly.
Ref: specs/008-f6-03-egress-network/data-model.md § Blocked Ranges
"""

import asyncio
import ipaddress
import json
import logging
import socket
import sys
from typing import Optional

import config  # noqa: E402  (config validates env vars on import, exits if invalid)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(message)s",
)
log = logging.getLogger("f6_egress_proxy")

# ---------------------------------------------------------------------------
# BLOCKED_RANGES — identical to frontend_runner/guard.py BLOCKED_RANGES.
# DO NOT IMPORT from guard.py; the proxy is a standalone image.
# Keep in sync via data-model.md § Blocked Ranges.
# ---------------------------------------------------------------------------
BLOCKED_RANGES = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/32",
        "10.0.0.0/8",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "255.255.255.255/32",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
        "::/128",
        "::ffff:0:0/96",
    )
)

ALLOWED_PORTS = frozenset({80, 443})

# ---------------------------------------------------------------------------
# Connection counter (FR-007)
# ---------------------------------------------------------------------------
_active_connections = 0


def is_blocked_ip(address: str) -> bool:
    """Return True if address falls in any blocked range."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True  # unparseable address → block
    return any(
        ip.version == net.version and ip in net for net in BLOCKED_RANGES
    )


def parse_connect_line(first_line: str):
    """Parse 'CONNECT host:port HTTP/1.x' and return (host, port).

    Raises:
        ValueError("non_connect")        — method is not CONNECT
        ValueError("invalid_connect_line") — cannot parse host:port
    """
    parts = first_line.strip().split()
    if len(parts) < 2:
        raise ValueError("invalid_connect_line")

    method = parts[0].upper()
    if method != "CONNECT":
        raise ValueError("non_connect")

    authority = parts[1]

    # Handle IPv6 literal: [::1]:80
    if authority.startswith("["):
        bracket_end = authority.find("]")
        if bracket_end == -1 or bracket_end + 1 >= len(authority) or authority[bracket_end + 1] != ":":
            raise ValueError("invalid_connect_line")
        host = authority[1:bracket_end]
        port_str = authority[bracket_end + 2:]
    else:
        if ":" not in authority:
            raise ValueError("invalid_connect_line")
        host, _, port_str = authority.rpartition(":")

    if not host:
        raise ValueError("invalid_connect_line")

    try:
        port = int(port_str)
    except (ValueError, TypeError):
        raise ValueError("invalid_connect_line")

    return host, port


def _json_403(reason: str, message: str) -> bytes:
    body = json.dumps({"error": {"code": "blocked_by_proxy", "message": message, "reason": reason}})
    response = (
        f"HTTP/1.1 403 Forbidden\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n"
        f"\r\n"
        f"{body}"
    )
    return response.encode()


_405 = b"HTTP/1.1 405 Method Not Allowed\r\nConnection: close\r\n\r\n"


async def _relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Copy bytes from reader to writer until EOF."""
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
) -> None:
    global _active_connections

    # FR-007: enforce max concurrent connections
    if _active_connections >= config.MAX_CONN:
        try:
            client_writer.close()
            await client_writer.wait_closed()
        except Exception:
            pass
        return

    _active_connections += 1
    client_addr = client_writer.get_extra_info("peername", ("?", 0))

    host: Optional[str] = None
    port: Optional[int] = None
    resolved: list[str] = []
    allowed = False
    reason: Optional[str] = None

    try:
        # Read the first request line (up to 8 KB)
        try:
            first_line_bytes = await asyncio.wait_for(
                client_reader.readline(), timeout=15
            )
        except asyncio.TimeoutError:
            return
        first_line = first_line_bytes.decode("latin-1", errors="replace")

        # FR-001, FR-002: parse CONNECT
        try:
            host, port = parse_connect_line(first_line)
        except ValueError as exc:
            err = str(exc)
            if err == "non_connect":
                client_writer.write(_405)
                await client_writer.drain()
                log.info("BLOCK -:- - non_connect")
                return
            else:
                client_writer.write(_json_403("invalid_connect_line", "Cannot parse CONNECT authority."))
                await client_writer.drain()
                reason = "invalid_connect_line"
                return

        # Drain remaining request headers (we do not need them)
        try:
            await asyncio.wait_for(
                _drain_headers(client_reader), timeout=10
            )
        except asyncio.TimeoutError:
            pass

        # FR-003: port check (before DNS)
        if port not in ALLOWED_PORTS:
            client_writer.write(
                _json_403("blocked_port", f"Port {port} is not permitted; only 80 and 443 are allowed.")
            )
            await client_writer.drain()
            reason = "blocked_port"
            return

        # FR-004: DNS resolution
        try:
            loop = asyncio.get_event_loop()
            infos = await loop.run_in_executor(
                None,
                lambda: socket.getaddrinfo(host, port, type=socket.SOCK_STREAM),
            )
            if not infos:
                raise socket.gaierror("empty result")
            resolved = list({sockaddr[0] for (_fam, _typ, _proto, _canon, sockaddr) in infos})
        except socket.gaierror:
            client_writer.write(
                _json_403("resolution_failed", f"Could not resolve hostname '{host}'.")
            )
            await client_writer.drain()
            reason = "resolution_failed"
            return

        # FR-005: blocked-range check on ALL resolved addresses
        for addr in resolved:
            if is_blocked_ip(addr):
                client_writer.write(
                    _json_403(
                        "blocked_address",
                        f"Hostname '{host}' resolved to a blocked address ({addr}).",
                    )
                )
                await client_writer.drain()
                reason = "blocked_address"
                return

        # FR-006: open upstream TCP connection and relay
        up_reader: Optional[asyncio.StreamReader] = None
        up_writer: Optional[asyncio.StreamWriter] = None
        last_exc: Optional[Exception] = None

        for addr in resolved:
            try:
                up_reader, up_writer = await asyncio.wait_for(
                    asyncio.open_connection(addr, port),
                    timeout=15,
                )
                last_exc = None
                break
            except (OSError, asyncio.TimeoutError) as exc:
                last_exc = exc

        if up_writer is None:
            client_writer.write(
                _json_403(
                    "upstream_connect_failed",
                    f"Could not connect to upstream '{host}:{port}'.",
                )
            )
            await client_writer.drain()
            reason = "upstream_connect_failed"
            return

        # Tunnel established
        allowed = True
        client_writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await client_writer.drain()

        # Bidirectional relay until either side closes
        await asyncio.gather(
            _relay(client_reader, up_writer),
            _relay(up_reader, client_writer),
            return_exceptions=True,
        )

    except (ConnectionResetError, BrokenPipeError):
        pass
    except Exception as exc:
        log.warning("handle_client unexpected error: %s", exc)
    finally:
        _active_connections -= 1

        # FR-009: structured access log
        resolved_str = ",".join(resolved) if resolved else "-"
        reason_str = reason if reason else "-"
        verdict = "ALLOW" if allowed else "BLOCK"
        host_port = f"{host}:{port}" if host and port else "-"
        log.info("%s %s %s %s", verdict, host_port, resolved_str, reason_str)

        try:
            client_writer.close()
            await client_writer.wait_closed()
        except Exception:
            pass


async def _drain_headers(reader: asyncio.StreamReader) -> None:
    """Read and discard HTTP headers until blank line."""
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break


async def main() -> None:
    server = await asyncio.start_server(
        handle_client,
        "0.0.0.0",
        config.LISTEN_PORT,
    )
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    log.info(
        "[f6_egress_proxy] listening on %s  max_conn=%d",
        addrs,
        config.MAX_CONN,
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("[f6_egress_proxy] shutting down")
