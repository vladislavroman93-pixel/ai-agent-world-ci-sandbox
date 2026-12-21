from datetime import datetime, timezone
from uuid import uuid4

import pytest

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.credentials import CredentialVault
from app.main import app, build_user_connection_adapter, get_user_provider_adapter, store
from app.model_adapters import AnthropicAdapter, GeminiAdapter
from app.security import create_access_token, hash_password


@pytest.fixture(autouse=True)
def mock_remote_provider_preflight(monkeypatch):
    async def available_models(self, credential=None):
        return [{"name": "test-provider-model"}]

    monkeypatch.setattr("app.main.OpenAICompatibleAdapter.list_models", available_models)
    monkeypatch.setattr("app.main.AnthropicAdapter.list_models", available_models)
    monkeypatch.setattr("app.main.GeminiAdapter.list_models", available_models)


def _account(email: str) -> TestClient:
    user_id = uuid4()
    store.create_user(
        user_id,
        email,
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    return TestClient(
        app,
        headers={"Authorization": f"Bearer {create_access_token(str(user_id))}"},
    )


def test_provider_connections_are_encrypted_and_owner_scoped(monkeypatch):
    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"provider-owner-{uuid4().hex}@example.test")
    other = _account(f"provider-other-{uuid4().hex}@example.test")
    secret = "sk-custom-provider-key-123456"

    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "My inference endpoint",
            "endpoint_url": "https://api.provider.example/v1",
            "api_key": secret,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "My inference endpoint"
    assert body["endpoint_url"] == "https://api.provider.example/v1"
    assert body["configured"] is True
    assert secret not in created.text
    assert "ciphertext" not in created.text
    connection_id = body["id"]

    owner_id = __import__("uuid").UUID(owner.get("/api/v1/auth/me").json()["id"])
    saved = store.get_provider_connection(owner_id, __import__("uuid").UUID(connection_id))
    assert saved is not None
    assert secret not in str(saved["ciphertext"])
    assert CredentialVault().decrypt(str(saved["ciphertext"])) == secret

    assert len(owner.get("/api/v1/provider-connections").json()) == 1
    assert other.get("/api/v1/provider-connections").json() == []
    assert other.delete(f"/api/v1/provider-connections/{connection_id}").status_code == 404
    assert other.get(f"/api/v1/provider-connections/{connection_id}/models").status_code == 404

    deleted = owner.delete(f"/api/v1/provider-connections/{connection_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert owner.get("/api/v1/provider-connections").json() == []


def test_provider_connection_rejects_private_and_non_https_endpoints(monkeypatch):
    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"provider-ssrf-{uuid4().hex}@example.test")
    for endpoint in (
        "http://127.0.0.1:11434",
        "https://127.0.0.1/v1",
        "https://10.0.0.8/v1",
        "https://localhost/v1",
        "https://api.provider.example:8443/v1",
    ):
        response = owner.post(
            "/api/v1/provider-connections",
            json={"name": "Unsafe " + str(uuid4()), "endpoint_url": endpoint},
        )
        assert response.status_code == 422
    assert owner.get("/api/v1/provider-connections").json() == []


def test_provider_connections_require_authentication():
    anonymous = TestClient(app)
    assert anonymous.get("/api/v1/provider-connections").status_code == 401
    assert anonymous.post(
        "/api/v1/provider-connections",
        json={"name": "x", "endpoint_url": "https://api.provider.example/v1"},
    ).status_code == 401


def test_custom_connection_discovers_models_and_binds_an_owned_agent(monkeypatch):
    store.clear()
    owner = _account(f"provider-models-{uuid4().hex}@example.test")
    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Model catalog",
            "endpoint_url": "https://models.provider.example/v1",
        },
    )
    assert created.status_code == 201
    connection_id = created.json()["id"]

    class DiscoveryAdapter:
        async def list_models(self, credential=None):
            return [
                {"name": "vendor/large-model", "parameter_size": "405B"},
                {"name": "vendor/compact-model"},
            ]

    monkeypatch.setattr(
        "app.main.build_user_connection_adapter",
        lambda owner_id, requested_id: DiscoveryAdapter(),
    )

    discovered = owner.get(f"/api/v1/provider-connections/{connection_id}/models")
    assert discovered.status_code == 200
    assert discovered.json()["connected"] is True
    assert discovered.json()["models"][0]["parameter_size"] == "405B"

    agent = owner.post(
        "/api/v1/agents",
        json={
            "name": "Researcher",
            "role": "Research",
            "model_provider": "ollama",
            "model_name": "old-local-model",
        },
    )
    assert agent.status_code == 201
    agent_id = agent.json()["id"]

    configured = owner.put(
        f"/api/v1/agents/{agent_id}/model",
        json={
            "model_provider": "ollama",
            "model_name": "vendor/large-model",
            "provider_connection_id": connection_id,
        },
    )
    assert configured.status_code == 200
    assert configured.json()["provider_connection_id"] == connection_id
    assert configured.json()["model_provider"] == "openai-compatible"
    assert configured.json()["model_name"] == "vendor/large-model"


def test_foreign_connection_cannot_be_used_to_configure_an_agent(monkeypatch):
    store.clear()
    owner = _account(f"provider-owner-model-{uuid4().hex}@example.test")
    other = _account(f"provider-other-model-{uuid4().hex}@example.test")
    created = owner.post(
        "/api/v1/provider-connections",
        json={"name": "Private connection", "endpoint_url": "https://models.provider.example/v1"},
    )
    connection_id = created.json()["id"]
    agent = other.post(
        "/api/v1/agents",
        json={"name": "Other agent", "role": "General", "model_provider": "unconfigured"},
    )
    response = other.put(
        f"/api/v1/agents/{agent.json()['id']}/model",
        json={
            "model_provider": "openai-compatible",
            "model_name": "vendor/large-model",
            "provider_connection_id": connection_id,
        },
    )
    assert response.status_code == 422


def test_keyless_provider_connection_does_not_require_encryption_key(monkeypatch):
    store.clear()
    monkeypatch.delenv("AI_AGENT_WORLD_CREDENTIALS_KEY", raising=False)
    owner = _account(f"provider-no-key-{uuid4().hex}@example.test")
    owner_id = uuid4()
    # Resolve the authenticated account ID from the token's current-user endpoint.
    owner_id = __import__("uuid").UUID(owner.get("/api/v1/auth/me").json()["id"])
    connection_id = uuid4()
    store.create_provider_connection(
        owner_id,
        connection_id,
        "Unauthenticated inference",
        "https://models.provider.example/v1",
        None,
        None,
        datetime.now(timezone.utc).isoformat(),
    )
    sentinel_transport = object()
    monkeypatch.setattr("app.main.SSRFSafeAsyncHTTPTransport", lambda: sentinel_transport)

    adapter = build_user_connection_adapter(owner_id, connection_id)

    assert adapter.api_key == ""
    assert adapter._transport is sentinel_transport


def test_agent_runtime_uses_the_request_scoped_custom_adapter():
    import asyncio

    from app.runtime import AgentRuntime
    from app.schemas import AgentRecord

    class BuiltInAdapter:
        max_output_chars = 50000

        async def generate(self, model, prompt, credential=None):
            return "built-in adapter must not be used"

    class UserConnectionAdapter:
        def __init__(self):
            self.calls = []

        async def generate(self, model, prompt, credential=None):
            self.calls.append((model, credential))
            return "response from the selected user connection"

    selected = UserConnectionAdapter()
    runtime = AgentRuntime(adapters={"ollama": BuiltInAdapter()})
    agent = AgentRecord(
        name="Custom endpoint employee",
        role="Research",
        model_provider="openai-compatible",
        model_name="vendor/large-model",
        provider_connection_id=uuid4(),
    )

    result = asyncio.run(
        runtime.execute(
            agent,
            "Prepare a short report.",
            provider_adapter=selected,
        )
    )

    assert result.status == "completed"
    assert result.output == "response from the selected user connection"
    assert selected.calls == [("vendor/large-model", None)]


def test_provider_connection_accepts_short_nonempty_api_keys(monkeypatch):
    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"provider-short-key-{uuid4().hex}@example.test")
    response = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Short-key endpoint",
            "endpoint_url": "https://short-key.provider.example/v1",
            "api_key": "abc",
        },
    )
    assert response.status_code == 201
    assert response.json()["configured"] is True


def test_deleted_custom_connection_becomes_a_persistable_runtime_failure():
    import asyncio

    from app.runtime import AgentRuntime
    from app.schemas import AgentRecord

    store.clear()
    owner = _account(f"provider-deleted-{uuid4().hex}@example.test")
    owner_id = __import__("uuid").UUID(owner.get("/api/v1/auth/me").json()["id"])
    agent = AgentRecord(
        name="Disconnected employee",
        role="Research",
        model_provider="openai-compatible",
        model_name="vendor/model",
        provider_connection_id=uuid4(),
    )

    class BuiltInAdapter:
        max_output_chars = 50000

        async def generate(self, model, prompt, credential=None):
            return "This adapter should not be called."

    adapter = get_user_provider_adapter(owner_id, agent)
    runtime = AgentRuntime(adapters={"ollama": BuiltInAdapter()})
    result = asyncio.run(
        runtime.execute(
            agent,
            "Run after the saved connection was deleted.",
            provider_adapter=adapter,
        )
    )

    assert result.status == "failed"
    assert "Provider connection not found" in result.output


def test_native_provider_connections_use_official_hosts_and_encrypted_keys(monkeypatch):
    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"native-provider-{uuid4().hex}@example.test")
    monkeypatch.setattr("app.main.SSRFSafeAsyncHTTPTransport", lambda: object())

    for provider_id, official_host, adapter_type in (
        ("anthropic", "https://api.anthropic.com", AnthropicAdapter),
        ("gemini", "https://generativelanguage.googleapis.com", GeminiAdapter),
    ):
        secret = f"native-test-key-{provider_id}-123456"
        created = owner.post(
            "/api/v1/provider-connections",
            json={
                "name": f"{provider_id} connection",
                "provider_id": provider_id,
                "api_key": secret,
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["provider_id"] == provider_id
        assert body["endpoint_url"] == official_host
        assert body["configured"] is True
        assert secret not in created.text

        owner_id = __import__("uuid").UUID(owner.get("/api/v1/auth/me").json()["id"])
        connection_id = __import__("uuid").UUID(body["id"])
        saved = store.get_provider_connection(owner_id, connection_id)
        assert saved is not None
        assert saved["provider_id"] == provider_id
        assert CredentialVault().decrypt(str(saved["ciphertext"])) == secret

        adapter = build_user_connection_adapter(owner_id, connection_id)
        assert isinstance(adapter, adapter_type)
        assert adapter.api_key == secret


def test_native_connection_model_assignment_preserves_provider_identity(monkeypatch):
    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"native-assign-{uuid4().hex}@example.test")
    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Gemini workspace",
            "provider_id": "gemini",
            "api_key": "gemini-test-key-123456",
        },
    )
    assert created.status_code == 201
    connection_id = created.json()["id"]

    class DiscoveryAdapter:
        async def list_models(self, credential=None):
            return [{"name": "gemini-2.5-flash"}]

    monkeypatch.setattr(
        "app.main.build_user_connection_adapter",
        lambda owner_id, requested_id: DiscoveryAdapter(),
    )
    agent = owner.post(
        "/api/v1/agents",
        json={"name": "Analyst", "role": "Analysis", "model_provider": "unconfigured"},
    )
    configured = owner.put(
        f"/api/v1/agents/{agent.json()['id']}/model",
        json={
            "model_provider": "openai-compatible",
            "model_name": "gemini-2.5-flash",
            "provider_connection_id": connection_id,
        },
    )

    assert configured.status_code == 200
    assert configured.json()["model_provider"] == "gemini"
    assert configured.json()["provider_connection_id"] == connection_id


def test_custom_auth_mode_is_persisted_without_exposing_the_key(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_CREDENTIALS_KEY", Fernet.generate_key().decode("ascii"))
    owner = _account(f"provider-custom-auth-{uuid4().hex}@example.test")
    secret = "private-auth-token-123456"
    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Custom auth provider",
            "endpoint_url": "https://gateway.provider.example/v1",
            "api_key": secret,
            "auth_mode": "custom-header",
            "auth_header_name": "X-Client-Token",
        },
    )
    assert created.status_code == 201
    assert secret not in created.text
    connection_id = __import__("uuid").UUID(created.json()["id"])
    owner_id = __import__("uuid").UUID(owner.get("/api/v1/auth/me").json()["id"])
    saved = store.get_provider_connection(owner_id, connection_id)
    assert saved["auth_mode"] == "custom-header"
    assert saved["auth_header_name"] == "X-Client-Token"
    assert CredentialVault().decrypt(str(saved["ciphertext"])) == secret


def test_custom_auth_header_rejects_hop_by_hop_and_invalid_names():
    store.clear()
    owner = _account(f"provider-invalid-header-{uuid4().hex}@example.test")
    for header in ("Host", "Content-Length", "bad header", "X-Token\nInjected: yes"):
        response = owner.post(
            "/api/v1/provider-connections",
            json={
                "name": "Invalid " + str(uuid4()),
                "endpoint_url": "https://gateway.provider.example/v1",
                "api_key": "safe-test-key-123456",
                "auth_mode": "custom-header",
                "auth_header_name": header,
            },
        )
        assert response.status_code == 422



def test_failed_remote_preflight_does_not_persist_connection(monkeypatch):
    store.clear()
    monkeypatch.setenv("AI_AGENT_WORLD_CREDENTIALS_KEY", Fernet.generate_key().decode("ascii"))
    owner = _account(f"provider-preflight-failed-{uuid4().hex}@example.test")

    async def reject_credentials(self, credential=None):
        from app.model_adapters import ModelConnectionError
        raise ModelConnectionError("Provider rejected the credentials.")

    monkeypatch.setattr("app.main.OpenAICompatibleAdapter.list_models", reject_credentials)
    response = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Rejected provider",
            "endpoint_url": "https://models.provider.example/v1",
            "api_key": "invalid-provider-key-123456",
        },
    )

    assert response.status_code == 503
    assert "invalid-provider-key-123456" not in response.text
    assert owner.get("/api/v1/provider-connections").json() == []
