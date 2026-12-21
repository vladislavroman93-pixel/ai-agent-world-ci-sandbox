import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

os.environ.setdefault("AI_AGENT_WORLD_AUTH_SECRET", "test-secret-with-at-least-32-characters")

from app.main import app, store
from app.security import create_access_token, hash_password


def make_client() -> tuple[TestClient, str]:
    user_id = uuid4()
    store.create_user(
        user_id,
        f"local-bridge-{uuid4().hex}@example.com",
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})
    return client, str(user_id)


def setup_function() -> None:
    store.clear()


def pair_one_device(client: TestClient) -> tuple[str, str]:
    pairing = client.post("/api/local-devices/pairing")
    assert pairing.status_code == 201
    code = pairing.json()["pairing_code"]
    paired = TestClient(app).post(
        "/api/local-devices/pair",
        json={"pairing_code": code, "name": "Test Ollama", "runtime_kinds": ["ollama"]},
    )
    assert paired.status_code == 201
    return code, paired.json()["device_id"]


def test_pairing_code_is_single_use_and_secret_is_not_listed() -> None:
    owner, _ = make_client()
    code, device_id = pair_one_device(owner)

    listed = owner.get("/api/local-devices")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == device_id
    assert listed.json()[0]["runtime_kinds"] == ["ollama"]
    assert "access_token" not in listed.text
    assert "refresh_token" not in listed.text

    replay = TestClient(app).post(
        "/api/local-devices/pair",
        json={"pairing_code": code, "name": "Replay", "runtime_kinds": ["ollama"]},
    )
    assert replay.status_code == 400


def test_device_revocation_is_owner_scoped() -> None:
    owner, _ = make_client()
    _, device_id = pair_one_device(owner)
    other, _ = make_client()

    denied = other.delete(f"/api/local-devices/{device_id}")
    assert denied.status_code == 404
    assert owner.get("/api/local-devices").json()[0]["revoked"] is False

    revoked = owner.delete(f"/api/local-devices/{device_id}")
    assert revoked.status_code == 204
    assert owner.get("/api/local-devices").json()[0]["revoked"] is True


def test_pairing_requires_authenticated_owner() -> None:
    response = TestClient(app).post("/api/local-devices/pairing")
    assert response.status_code == 401


def test_websocket_rejects_missing_device_credentials() -> None:
    client = TestClient(app)
    with pytest.raises(WebSocketDisconnect) as error:
        with client.websocket_connect("/api/local-bridge/ws"):
            pass
    assert error.value.code == 4401

def test_one_device_can_pair_both_local_runtimes() -> None:
    owner, _ = make_client()
    pairing = owner.post("/api/local-devices/pairing")
    assert pairing.status_code == 201

    paired = TestClient(app).post(
        "/api/local-devices/pair",
        json={
            "pairing_code": pairing.json()["pairing_code"],
            "name": "Both local runtimes",
            "runtime_kinds": ["ollama", "lm-studio"],
        },
    )
    assert paired.status_code == 201

    listed = owner.get("/api/local-devices")
    assert listed.status_code == 200
    assert listed.json()[0]["runtime_kinds"] == ["ollama", "lm-studio"]
