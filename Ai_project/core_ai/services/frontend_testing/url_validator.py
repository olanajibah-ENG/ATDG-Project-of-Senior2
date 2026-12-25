"""F6 SSRF L1 target URL validation."""

import ipaddress
import socket
from urllib.parse import urlparse

from .errors import validation_error

BLOCKED_RANGES = tuple(ipaddress.ip_network(cidr) for cidr in (
    "0.0.0.0/32", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
    "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10",
))
BLOCKED_HOST_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}
ALLOWED_PORTS = {80, 443}
MAX_URL_LENGTH = 2048
METADATA_HOSTS = {"169.254.169.254"}


def _public_error(url: str) -> None:
    raise validation_error(
        "Target URL must be a public http/https URL on ports 80 or 443 only.",
        {"field": "target_url", "value": url},
    )


def _is_blocked_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(ip.version == network.version and ip in network for network in BLOCKED_RANGES)


def validate_target_url(url: str) -> None:
    """Reject malformed, non-public, or disallowed target URLs."""
    if not isinstance(url, str) or not url:
        _public_error(url)
    if len(url) > MAX_URL_LENGTH:
        raise validation_error("Target URL exceeds the maximum length of 2048 characters.", {"field": "target_url", "value": url})

    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise validation_error("Invalid URL format.", {"field": "target_url", "value": url}) from exc

    if parsed.scheme.lower() not in ("http", "https"):
        raise validation_error("Target URL must use http or https scheme only.", {"field": "target_url", "value": url})
    if parsed.username is not None or parsed.password is not None:
        raise validation_error("Target URL cannot contain username or password information.", {"field": "target_url", "value": url})
    if not hostname:
        raise validation_error("Target URL must have a valid hostname.", {"field": "target_url", "value": url})
    if port is not None and port not in ALLOWED_PORTS:
        raise validation_error("Target URL must use port 80 or 443 only.", {"field": "target_url", "value": url, "port": port})

    effective_port = port or (80 if parsed.scheme.lower() == "http" else 443)
    hostname_lower = hostname.rstrip(".").lower()
    if hostname_lower in METADATA_HOSTS:
        _public_error(url)
    if hostname_lower in BLOCKED_HOST_NAMES or hostname_lower.endswith(".localhost"):
        _public_error(url)

    addresses = []
    try:
        ipaddress.ip_address(hostname)
        addresses.append(hostname)
    except ValueError:
        try:
            resolved = socket.getaddrinfo(hostname, effective_port, type=socket.SOCK_STREAM)
            addresses.extend(sockaddr[0] for _family, _type, _proto, _canonname, sockaddr in resolved)
        except socket.gaierror:
            raise validation_error("Target URL hostname could not be resolved.", {"field": "target_url", "value": url})

    if not addresses:
        _public_error(url)
    for address in addresses:
        if _is_blocked_ip(address):
            _public_error(url)
