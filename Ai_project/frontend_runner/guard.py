"""F6 browser-level guard (L2)."""

import ipaddress
import re
import socket
from urllib.parse import urlparse


BLOCKED_RANGES = tuple(ipaddress.ip_network(cidr) for cidr in (
    "0.0.0.0/32", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
    "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
    "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32",
    "::1/128", "fc00::/7", "fe80::/10", "ff00::/8", "::/128",
    "::ffff:0:0/96",
))
ALLOWED_PORTS = {80, 443}
MAX_URL_LENGTH = 2048
BLOCKED_HOST_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "host.docker.internal"}


class GuardError(ValueError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


def _is_alternate_ipv4(host: str) -> bool:
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", host.lower()) or re.fullmatch(r"(?:[0-9]+\.){1,3}[0-9]+", host):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return True
    return False


def is_blocked_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    return any(ip.version == network.version and ip in network for network in BLOCKED_RANGES)


def validate_url(url: str) -> dict:
    if not isinstance(url, str) or not url:
        raise GuardError("Target URL is required.", {"field": "target_url", "value": url})
    if len(url) > MAX_URL_LENGTH:
        raise GuardError("Target URL exceeds 2048 characters.", {"field": "target_url", "value": url})
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise GuardError("Invalid target URL.", {"field": "target_url", "value": url}) from exc

    if parsed.scheme.lower() not in ("http", "https"):
        raise GuardError("Target URL must use http or https.", {"field": "target_url", "value": url})
    if parsed.username is not None or parsed.password is not None:
        raise GuardError("Target URL cannot contain username or password.", {"field": "target_url", "value": url})
    if not host:
        raise GuardError("Target URL must contain a hostname.", {"field": "target_url", "value": url})

    effective_port = port or (80 if parsed.scheme.lower() == "http" else 443)
    if effective_port not in ALLOWED_PORTS:
        raise GuardError("Target URL must use port 80 or 443.", {"field": "target_url", "value": url, "port": effective_port})

    host_lower = host.rstrip(".").lower()
    if host_lower in BLOCKED_HOST_NAMES or host_lower.endswith(".localhost"):
        raise GuardError("Target URL cannot use localhost.", {"field": "target_url", "value": url})
    if _is_alternate_ipv4(host_lower):
        raise GuardError("Target URL cannot use alternate IPv4 notation.", {"field": "target_url", "value": url})

    addresses = []
    try:
        ipaddress.ip_address(host)
        addresses.append(host)
    except ValueError:
        try:
            resolved = socket.getaddrinfo(host, effective_port, type=socket.SOCK_STREAM)
            addresses.extend(sockaddr[0] for _family, _type, _proto, _canonname, sockaddr in resolved)
        except socket.gaierror as exc:
            raise GuardError("Target URL hostname could not be resolved.", {"field": "target_url", "value": url}) from exc

    for address in set(addresses):
        if is_blocked_ip(address):
            raise GuardError("Target URL resolved to a blocked address.", {
                "field": "target_url", "value": url, "resolved_address": address
            })

    return {"url": parsed.geturl(), "hostname": host, "port": effective_port, "addresses": sorted(set(addresses))}


def validate_redirect_url(url: str) -> dict:
    return validate_url(url)
