import os
from datetime import datetime, timezone
from uuid import uuid4

os.environ.setdefault("AI_AGENT_WORLD_AUTH_SECRET", "test-secret-with-at-least-32-characters")

from fastapi.testclient import TestClient

from app.main import app, store
from app.security import create_access_token, hash_password


def make_authenticated_client() -> TestClient:
    user_id = uuid4()
    store.create_user(
        user_id,
        f"provider-detect-{uuid4().hex}@example.com",
        hash_password("test-password-long"),
        datetime.now(timezone.utc).isoformat(),
    )
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {create_access_token(str(user_id))}"})
    return client


def setup_function() -> None:
    store.clear()


def test_detect_endpoint_returns_provider_hint_without_echoing_secret() -> None:
    client = make_authenticated_client()
    secret = "sk-ant-api03-example-private-key"
    response = client.post(
        "/api/v1/provider-connections/detect",
        json={"api_key": secret},
    )

    assert response.status_code == 200
    assert response.json()["provider_id"] == "anthropic"
    assert response.json()["needs_endpoint"] is False
    assert secret not in response.text


def test_detect_endpoint_keeps_unknown_keys_in_generic_flow() -> None:
    client = make_authenticated_client()
    response = client.post(
        "/api/v1/provider-connections/detect",
        json={"api_key": "custom-provider-secret-123"},
    )

    assert response.status_code == 200
    assert response.json()["provider_id"] is None
    assert response.json()["needs_endpoint"] is True


def test_detect_endpoint_requires_authentication() -> None:
    response = TestClient(app).post(
        "/api/v1/provider-connections/detect",
        json={"api_key": "sk-ant-api03-example-private-key"},
    )
    assert response.status_code == 401
