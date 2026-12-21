import asyncio
import socket

import pytest

from app.provider_connections import (
    EndpointPolicyError,
    SSRFGuardedNetworkBackend,
    validate_custom_endpoint,
)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://provider.example/v1",
        "https://127.0.0.1/v1",
        "https://[::1]/v1",
        "https://localhost/v1",
        "https://api.local/v1",
        "https://api.internal/v1",
        "https://user:pass@provider.example/v1",
        "https://provider.example/v1?token=x",
        "https://provider.example/v1#fragment",
        "https://provider.example:8443/v1",
        "file:///etc/passwd",
    ],
)
def test_custom_endpoint_rejects_unsafe_urls(endpoint):
    with pytest.raises(EndpointPolicyError):
        validate_custom_endpoint(endpoint)


def test_custom_endpoint_normalizes_public_https_url():
    assert validate_custom_endpoint("https://API.Provider.Example:443/v1/") == "https://api.provider.example/v1"


class FakeBackend:
    def __init__(self):
        self.calls = []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.calls.append((host, port))
        return "connected"

    async def sleep(self, seconds):
        return None


def _dns_record(address, port=443):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sockaddr = (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
    return (family, socket.SOCK_STREAM, 6, "", sockaddr)


def test_dns_rebinding_mixed_public_and_private_answers_are_blocked(monkeypatch):
    fake = FakeBackend()
    backend = SSRFGuardedNetworkBackend(fake)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [_dns_record("93.184.216.34"), _dns_record("127.0.0.1")],
    )

    with pytest.raises(OSError, match="non-public"):
        asyncio.run(backend.connect_tcp("provider.example", 443))

    assert fake.calls == []


def test_network_backend_pins_the_checked_public_ip(monkeypatch):
    fake = FakeBackend()
    backend = SSRFGuardedNetworkBackend(fake)
    lookups = []
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *args, **kwargs: lookups.append(host) or [_dns_record("93.184.216.34")],
    )

    result = asyncio.run(backend.connect_tcp("provider.example", 443))

    assert result == "connected"
    assert lookups == ["provider.example."]
    assert fake.calls == [("93.184.216.34", 443)]


def test_network_backend_rejects_non_https_ports_before_dns():
    backend = SSRFGuardedNetworkBackend(FakeBackend())
    with pytest.raises(OSError, match="TCP/443"):
        asyncio.run(backend.connect_tcp("provider.example", 8080))


def test_httpx_transport_uses_the_guarded_network_backend():
    from app.provider_connections import SSRFSafeAsyncHTTPTransport, SSRFGuardedNetworkBackend

    transport = SSRFSafeAsyncHTTPTransport()
    try:
        assert isinstance(transport._pool._network_backend, SSRFGuardedNetworkBackend)
    finally:
        import asyncio
        asyncio.run(transport.aclose())
