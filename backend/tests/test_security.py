import os
from uuid import uuid4

import pytest

os.environ.setdefault("AI_AGENT_WORLD_AUTH_SECRET", "test-secret-with-at-least-32-characters")

from app.security import (
    TOKEN_LIFETIME_SECONDS,
    create_access_token,
    decode_access_token,
)


def test_access_token_round_trip(monkeypatch) -> None:
    monkeypatch.setenv("AI_AGENT_WORLD_AUTH_SECRET", "test-secret-with-at-least-32-characters")
    user_id = str(uuid4())
    token = create_access_token(user_id)
    assert decode_access_token(token) == user_id


@pytest.mark.parametrize("token", ["", "not-a-token", "%%%..", "a.b.c", "a.b.c.extra"])
def test_malformed_access_tokens_are_rejected(token: str) -> None:
    with pytest.raises(ValueError, match="Invalid access token"):
        decode_access_token(token)


def test_oversized_access_token_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid access token"):
        decode_access_token("a" * 4097)


def test_expired_access_token_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr("app.security.time.time", lambda: 1_000)
    token = create_access_token(str(uuid4()))
    monkeypatch.setattr("app.security.time.time", lambda: 1_000 + TOKEN_LIFETIME_SECONDS + 1)
    with pytest.raises(ValueError, match="Invalid access token"):
        decode_access_token(token)


def test_future_issued_access_token_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr("app.security.time.time", lambda: 2_000)
    token = create_access_token(str(uuid4()))
    monkeypatch.setattr("app.security.time.time", lambda: 1_000)
    with pytest.raises(ValueError, match="Invalid access token"):
        decode_access_token(token)
