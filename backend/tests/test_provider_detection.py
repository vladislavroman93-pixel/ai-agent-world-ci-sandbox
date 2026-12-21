import pytest

from app.provider_detection import detect_provider_from_key


@pytest.mark.parametrize(
    ("key", "provider", "endpoint_required"),
    [
        ("sk-ant-api03-example-key", "anthropic", False),
        ("AIzaSyExampleGoogleKey123", "gemini", False),
        ("gsk_example-groq-key", "openai-compatible", False),
        ("xai-example-key-123", "openai-compatible", False),
        ("sk-proj-example-openai-key", "openai-compatible", True),
    ],
)
def test_detects_distinctive_provider_key_prefixes(key, provider, endpoint_required):
    result = detect_provider_from_key(key)
    assert result.provider_id == provider
    assert result.needs_endpoint is endpoint_required
    assert key not in repr(result)


def test_unknown_key_falls_back_to_generic_endpoint_flow():
    result = detect_provider_from_key("provider-secret-123456")
    assert result.provider_id is None
    assert result.needs_endpoint is True
    assert result.protocol == "openai-compatible"


@pytest.mark.parametrize("key", ["", "short", "valid-key\nwith-line-break", "x" * 4097])
def test_rejects_invalid_api_key_input(key):
    with pytest.raises(ValueError):
        detect_provider_from_key(key)
