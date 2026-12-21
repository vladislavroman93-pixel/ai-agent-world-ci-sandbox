import pytest
from cryptography.fernet import Fernet

from app.credentials import CredentialVault, CredentialVaultError
from app.storage import SQLiteStore
from uuid import uuid4


def test_credential_vault_encrypts_and_decrypts_secret():
    vault = CredentialVault(Fernet.generate_key().decode("ascii"))
    ciphertext = vault.encrypt("example-user-key-123456")
    assert ciphertext != "example-user-key-123456"
    assert "example-user-key-123456" not in ciphertext
    assert vault.decrypt(ciphertext) == "example-user-key-123456"


def test_credential_vault_requires_a_valid_key():
    with pytest.raises(CredentialVaultError):
        CredentialVault("")
    with pytest.raises(CredentialVaultError):
        CredentialVault("not-a-fernet-key")


def test_credential_vault_rejects_empty_or_oversized_secrets():
    vault = CredentialVault(Fernet.generate_key().decode("ascii"))
    with pytest.raises(ValueError):
        vault.encrypt("")
    with pytest.raises(ValueError):
        vault.encrypt("x" * 4097)


def test_provider_credentials_are_scoped_to_owner_and_provider():
    store = SQLiteStore(":memory:")
    owner_a, owner_b = uuid4(), uuid4()
    store.create_user(owner_a, "a@example.test", "hash-a", "2026-01-01T00:00:00Z")
    store.create_user(owner_b, "b@example.test", "hash-b", "2026-01-01T00:00:00Z")

    store.save_provider_credential(owner_a, "openai-compatible", "cipher-a", "1234", "now")
    store.save_provider_credential(owner_b, "openai-compatible", "cipher-b", "9876", "now")

    assert store.get_provider_credential(owner_a, "openai-compatible") == "cipher-a"
    assert store.get_provider_credential(owner_b, "openai-compatible") == "cipher-b"
    assert store.get_provider_credential(owner_a, "another-provider") is None
    assert store.get_provider_credential_metadata(owner_a, "openai-compatible") == {
        "last_four": "1234",
        "updated_at": "now",
    }
    assert store.delete_provider_credential(owner_a, "openai-compatible") is True
    assert store.get_provider_credential(owner_a, "openai-compatible") is None
    assert store.get_provider_credential(owner_b, "openai-compatible") == "cipher-b"
