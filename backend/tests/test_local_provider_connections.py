import os
from datetime import datetime, timezone
from uuid import uuid4, UUID

from fastapi.testclient import TestClient

os.environ.setdefault("AI_AGENT_WORLD_AUTH_SECRET", "test-secret-with-at-least-32-characters")

from app.main import app, store, build_user_connection_adapter
from app.security import create_access_token, hash_password
from app.local_bridge import LocalRuntimeAdapter


def make_owner() -> tuple[TestClient, str]:
    user_id = uuid4()
    store.create_user(
        user_id,
        f"local-provider-{uuid4().hex}@example.com",
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})
    return client, str(user_id)


def setup_function() -> None:
    store.clear()


def create_paired_device(client: TestClient, runtime_kind: str = "ollama") -> str:
    pairing = client.post("/api/local-devices/pairing")
    assert pairing.status_code == 201
    redeemed = TestClient(app).post(
        "/api/local-devices/pair",
        json={
            "pairing_code": pairing.json()["pairing_code"],
            "name": "Local Ollama",
            "runtime_kinds": [runtime_kind],
        },
    )
    assert redeemed.status_code == 201
    return redeemed.json()["device_id"]


def test_local_ollama_provider_connection_is_owner_scoped() -> None:
    owner, owner_id = make_owner()
    device_id = create_paired_device(owner)

    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "My local Ollama",
            "provider_id": "local-ollama",
            "local_device_id": device_id,
        },
    )
    assert created.status_code == 201
    assert created.json()["provider_id"] == "local-ollama"
    assert created.json()["local_device_id"] == device_id
    assert created.json()["endpoint_url"] == "local://ollama"
    assert created.json()["configured"] is False

    adapter = build_user_connection_adapter(UUID(owner_id), UUID(created.json()["id"]))
    assert isinstance(adapter, LocalRuntimeAdapter)
    assert adapter.runtime_kind == "ollama"

    other, _ = make_owner()
    denied = other.post(
        "/api/v1/provider-connections",
        json={
            "name": "Stolen device reference",
            "provider_id": "local-ollama",
            "local_device_id": device_id,
        },
    )
    assert denied.status_code == 404


def test_local_provider_rejects_custom_urls_and_api_keys() -> None:
    owner, _ = make_owner()
    device_id = create_paired_device(owner)
    response = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Invalid local connection",
            "provider_id": "local-ollama",
            "local_device_id": device_id,
            "endpoint_url": "http://127.0.0.1:11434",
            "api_key": "should-not-be-accepted",
        },
    )
    assert response.status_code == 422


def test_local_provider_connection_is_not_silently_replaced_when_device_offline() -> None:
    owner, _ = make_owner()
    device_id = create_paired_device(owner)
    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "Offline local model",
            "provider_id": "local-ollama",
            "local_device_id": device_id,
        },
    )
    assert created.status_code == 201
    models = owner.get(f"/api/v1/provider-connections/{created.json()['id']}/models")
    assert models.status_code == 503
    assert "offline" in models.json()["detail"].lower()


def test_local_lm_studio_provider_connection_can_be_bound() -> None:
    owner, owner_id = make_owner()
    device_id = create_paired_device(owner, "lm-studio")
    created = owner.post(
        "/api/v1/provider-connections",
        json={
            "name": "My local LM Studio",
            "provider_id": "local-lm-studio",
            "local_device_id": device_id,
        },
    )
    assert created.status_code == 201
    adapter = build_user_connection_adapter(UUID(owner_id), UUID(created.json()["id"]))
    assert isinstance(adapter, LocalRuntimeAdapter)
    assert adapter.runtime_kind == "lm-studio"

def test_both_local_provider_adapters_can_share_one_paired_device() -> None:
    owner, owner_id = make_owner()
    pairing = owner.post("/api/local-devices/pairing")
    assert pairing.status_code == 201
    redeemed = TestClient(app).post(
        "/api/local-devices/pair",
        json={
            "pairing_code": pairing.json()["pairing_code"],
            "name": "Both local runtimes",
            "runtime_kinds": ["ollama", "lm-studio"],
        },
    )
    assert redeemed.status_code == 201
    device_id = redeemed.json()["device_id"]

    for runtime_kind in ("ollama", "lm-studio"):
        created = owner.post(
            "/api/v1/provider-connections",
            json={
                "name": f"Local {runtime_kind}",
                "provider_id": f"local-{runtime_kind}",
                "local_device_id": device_id,
            },
        )
        assert created.status_code == 201
        adapter = build_user_connection_adapter(UUID(owner_id), UUID(created.json()["id"]))
        assert isinstance(adapter, LocalRuntimeAdapter)
        assert adapter.runtime_kind == runtime_kind
