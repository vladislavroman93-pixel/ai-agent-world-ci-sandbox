from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

import httpx
from httpcore._backends.auto import AutoBackend


class EndpointPolicyError(ValueError):
    """Raised when a user-supplied model endpoint violates outbound policy."""


def validate_custom_endpoint(value: str) -> str:
    """Normalize a remote OpenAI-compatible HTTPS base URL.

    Only public DNS hostnames on TCP/443 are accepted. IP literals, credentials,
    query strings, fragments, local hostnames and ambiguous URL forms are rejected.
    DNS results are checked again by the network backend at connection time.
    """
    if not isinstance(value, str) or not value or len(value) > 512:
        raise EndpointPolicyError("Endpoint URL must contain 1 to 512 characters.")
    if value != value.strip() or any(ord(char) < 33 for char in value):
        raise EndpointPolicyError("Endpoint URL contains whitespace or control characters.")
    if "\\" in value or "?" in value or "#" in value:
        raise EndpointPolicyError("Endpoint URL cannot contain a query, fragment or backslash.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise EndpointPolicyError("Endpoint URL is malformed.") from exc
    if parsed.scheme.lower() != "https" or not parsed.netloc or not parsed.hostname:
        raise EndpointPolicyError("Custom endpoints must use an absolute HTTPS URL.")
    if parsed.username is not None or parsed.password is not None:
        raise EndpointPolicyError("Endpoint URL must not contain embedded credentials.")
    if parsed.query or parsed.fragment:
        raise EndpointPolicyError("Endpoint URL cannot contain a query or fragment.")
    if port not in (None, 443):
        raise EndpointPolicyError("Custom remote endpoints must use HTTPS port 443.")
    try:
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise EndpointPolicyError("Endpoint hostname is invalid.") from exc
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise EndpointPolicyError("Use a public DNS hostname, not an IP address.")
    if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise EndpointPolicyError("Local and single-label hostnames are not allowed.")
    labels = host.split(".")
    if len(host) > 253 or any(
        not label or len(label) > 63
        or re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) is None
        for label in labels
    ):
        raise EndpointPolicyError("Endpoint hostname is invalid.")
    path = parsed.path.rstrip("/")
    if len(path) > 512:
        raise EndpointPolicyError("Endpoint path is too long.")
    return urlunsplit(("https", host, path, "", ""))


class SSRFGuardedNetworkBackend:
    """Resolve and pin every new TCP connection to a verified public IP.

    The TLS handshake still receives the original hostname from httpcore, so SNI
    and certificate hostname verification remain enabled. The socket connects to
    the exact IP that was checked, avoiding a second DNS lookup and DNS rebinding.
    """

    def __init__(self, backend=None) -> None:
        self._backend = backend or AutoBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ):
        if port != 443:
            raise OSError("Outbound model connections are restricted to TCP/443.")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise OSError("IP-literal model endpoints are not allowed.")
        try:
            records = await asyncio.wait_for(
                asyncio.to_thread(
                    socket.getaddrinfo,
                    host.rstrip(".") + ".",
                    port,
                    socket.AF_UNSPEC,
                    socket.SOCK_STREAM,
                ),
                timeout=min(timeout or 5.0, 5.0),
            )
        except Exception as exc:
            raise OSError("Model endpoint DNS resolution failed.") from exc
        addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
        for record in records:
            try:
                address = ipaddress.ip_address(record[4][0].split("%", 1)[0])
            except (ValueError, IndexError, TypeError):
                raise OSError("Model endpoint resolved to an invalid address.") from None
            if not address.is_global or address.is_private or address.is_loopback or address.is_link_local or address.is_multicast or address.is_reserved or address.is_unspecified:
                raise OSError("Model endpoint resolved to a non-public network address.")
            addresses.append(address)
        if not addresses or len(addresses) > 32:
            raise OSError("Model endpoint returned an invalid number of DNS addresses.")
        # Connect directly to the vetted address. httpcore retains the original
        # origin hostname for TLS SNI and certificate verification.
        return await self._backend.connect_tcp(
            str(addresses[0]),
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options=None):
        raise OSError("Unix sockets are not allowed for user-configured model endpoints.")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class SSRFSafeAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """HTTPX transport with connection-time DNS validation and IP pinning."""

    def __init__(self) -> None:
        super().__init__(verify=True, trust_env=False, retries=0)
        pool = getattr(self, "_pool", None)
        if pool is None or not hasattr(pool, "_network_backend"):
            raise RuntimeError("The HTTP transport cannot enforce outbound address policy.")
        pool._network_backend = SSRFGuardedNetworkBackend()
