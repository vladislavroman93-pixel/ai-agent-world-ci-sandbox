from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken


class CredentialVaultError(RuntimeError):
    pass


class CredentialVault:
    """Encrypts user provider credentials with an application-managed Fernet key.

    The key must be supplied through AI_AGENT_WORLD_CREDENTIALS_KEY and kept
    outside the database/repository. No plaintext fallback is permitted.
    """

    def __init__(self, key: str | None = None) -> None:
        configured = key if key is not None else os.getenv(
            "AI_AGENT_WORLD_CREDENTIALS_KEY", ""
        )
        if not configured:
            raise CredentialVaultError(
                "User credential storage is not configured on this server."
            )
        try:
            self._fernet = Fernet(configured.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise CredentialVaultError(
                "The server credential encryption key is invalid."
            ) from exc

    def encrypt(self, secret: str) -> str:
        if not isinstance(secret, str) or not secret or len(secret) > 4096:
            raise ValueError("Credential must contain between 1 and 4096 characters.")
        return self._fernet.encrypt(secret.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
            raise CredentialVaultError(
                "Stored provider credential could not be decrypted."
            ) from exc
