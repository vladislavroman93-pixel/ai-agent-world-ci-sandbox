import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import time
from uuid import UUID

PBKDF2_ITERATIONS = 310_000
TOKEN_LIFETIME_SECONDS = 60 * 60 * 12
MAX_ACCESS_TOKEN_LENGTH = 4096


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not value or any(
        character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for character in value
    ):
        raise ValueError("Invalid base64url segment")
    padded = value + "=" * (-len(value) % 4)
    return base64.b64decode(padded, altchars=b"-_", validate=True)


def _auth_secret() -> bytes:
    secret = os.getenv("AI_AGENT_WORLD_AUTH_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("AI_AGENT_WORLD_AUTH_SECRET must contain at least 32 characters")
    return secret.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$" + str(PBKDF2_ITERATIONS) + "$" + _b64encode(salt) + "$" + _b64encode(derived)


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt_text, expected_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        if iterations < 100_000 or iterations > 1_000_000:
            return False
        salt = _b64decode(salt_text)
        expected = _b64decode(expected_text)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: str, token_version: int = 0) -> str:
    UUID(user_id)
    now = int(time.time())
    header = _b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64encode(json.dumps(
        {"sub": user_id, "iat": now, "exp": now + TOKEN_LIFETIME_SECONDS, "ver": token_version},
        separators=(",", ":"),
    ).encode())
    message = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(_auth_secret(), message, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64encode(signature)}"


def decode_access_token(token: str) -> str:
    try:
        if not isinstance(token, str) or not token or len(token) > MAX_ACCESS_TOKEN_LENGTH:
            raise ValueError("Invalid token length")
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token structure")
        header_text, payload_text, signature_text = parts
        message = f"{header_text}.{payload_text}".encode("ascii")
        expected = hmac.new(_auth_secret(), message, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64decode(signature_text)):
            raise ValueError("Invalid token signature")
        header = json.loads(_b64decode(header_text))
        payload = json.loads(_b64decode(payload_text))
        if header != {"alg": "HS256", "typ": "JWT"}:
            raise ValueError("Unsupported token header")
        if not isinstance(payload, dict):
            raise ValueError("Invalid token payload")
        issued_at = payload.get("iat")
        expires_at = payload.get("exp")
        subject = payload.get("sub")
        token_version = payload.get("ver", 0)
        now = int(time.time())
        if (
            type(issued_at) is not int
            or type(expires_at) is not int
            or not isinstance(subject, str)
            or type(token_version) is not int
            or token_version < 0
            or issued_at > now + 60
            or expires_at <= now
            or expires_at <= issued_at
            or expires_at - issued_at > TOKEN_LIFETIME_SECONDS
        ):
            raise ValueError("Invalid token claims")
        return str(UUID(subject))
    except (binascii.Error, KeyError, TypeError, ValueError, UnicodeError, OverflowError) as exc:
        raise ValueError("Invalid access token") from exc

def decode_access_token_version(token: str) -> int:
    decode_access_token(token)
    payload = json.loads(_b64decode(token.split(".")[1]))
    version = payload.get("ver", 0)
    if type(version) is not int or version < 0:
        raise ValueError("Invalid access token version")
    return version


def auth_rate_limit_fingerprint(client_host: str, endpoint: str) -> str:
    """Pseudonymize the client address before storing a short-lived rate-limit key."""
    message = f"{endpoint}:{client_host}".encode("utf-8")
    return hmac.new(_auth_secret(), message, hashlib.sha256).hexdigest()
