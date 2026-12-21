from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from cryptography.fernet import Fernet

from app.main import app, store
from app.security import create_access_token, hash_password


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


def test_provider_credential_api_masks_secret_and_isolates_accounts(monkeypatch):
    from app.credentials import CredentialVault

    store.clear()
    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    owner = _account(f"owner-{uuid4().hex}@example.test")
    other = _account(f"other-{uuid4().hex}@example.test")
    path = "/api/v1/model-providers/openai-compatible/credentials"
    secret = "sk-test-user-key-987654"

    missing = owner.get(path)
    assert missing.status_code == 200
    assert missing.json()["configured"] is False
    assert missing.json()["masked_suffix"] is None

    saved = owner.put(path, json={"api_key": secret})
    assert saved.status_code == 200
    assert saved.json() == {
        "provider_id": "openai-compatible",
        "configured": True,
    }

    status = owner.get(path)
    assert status.status_code == 200
    assert status.json()["configured"] is True
    assert status.json()["masked_suffix"] == f"••••{secret[-4:]}"
    assert secret not in status.text

    owner_id = store.get_user_by_email(
        owner.get("/api/v1/auth/me").json()["email"]
    )["id"]
    encrypted = store.get_provider_credential(__import__("uuid").UUID(owner_id), "openai-compatible")
    assert encrypted is not None
    assert secret not in encrypted
    assert CredentialVault().decrypt(encrypted) == secret

    other_status = other.get(path)
    assert other_status.status_code == 200
    assert other_status.json()["configured"] is False
    assert other_status.json()["masked_suffix"] is None

    removed = owner.delete(path)
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True
    assert owner.get(path).json()["configured"] is False
    assert other.get(path).json()["configured"] is False


def test_provider_credential_api_requires_authentication(monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv(
        "AI_AGENT_WORLD_CREDENTIALS_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    anonymous = TestClient(app)
    path = "/api/v1/model-providers/openai-compatible/credentials"

    assert anonymous.get(path).status_code == 401
    assert anonymous.put(path, json={"api_key": "sk-test-key-123456"}).status_code == 401
    assert anonymous.delete(path).status_code == 401


def test_provider_credential_api_rejects_unsupported_provider():
    store.clear()
    owner = _account(f"unsupported-{uuid4().hex}@example.test")
    response = owner.get("/api/v1/model-providers/ollama/credentials")
    assert response.status_code == 404
