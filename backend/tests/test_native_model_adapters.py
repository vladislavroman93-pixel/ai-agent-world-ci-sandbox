import asyncio

import httpx
import pytest

from app.model_adapters import AnthropicAdapter, GeminiAdapter, ModelConnectionError


def _response(request: httpx.Request, payload: dict) -> httpx.Response:
    return httpx.Response(200, json=payload, request=request)


def test_anthropic_native_model_discovery_paginates_and_preserves_display_name():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.params.get("after_id") == "claude-sonnet":
            return _response(request, {
                "data": [{"id": "claude-opus", "display_name": "Claude Opus"}],
                "has_more": False,
                "last_id": "claude-opus",
            })
        return _response(request, {
            "data": [{"id": "claude-sonnet", "display_name": "Claude Sonnet"}],
            "has_more": True,
            "last_id": "claude-sonnet",
        })

    adapter = AnthropicAdapter(
        api_key="anthropic-test-key",
        transport=httpx.MockTransport(handler),
    )
    models = asyncio.run(adapter.list_models())

    assert [item["name"] for item in models] == ["claude-sonnet", "claude-opus"]
    assert models[0]["display_name"] == "Claude Sonnet"
    assert len(requests) == 2
    assert all(request.headers["x-api-key"] == "anthropic-test-key" for request in requests)
    assert all(request.headers["anthropic-version"] == "2023-06-01" for request in requests)
    assert all(request.url.path == "/v1/models" for request in requests)


def test_anthropic_native_generation_normalizes_text_and_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["payload"] = request.read().decode()
        return _response(request, {
            "content": [
                {"type": "text", "text": "Hello"},
                {"type": "tool_use", "id": "tool_1", "name": "lookup", "input": {}},
                {"type": "text", "text": "world"},
            ],
            "usage": {"input_tokens": 13, "output_tokens": 7},
        })

    adapter = AnthropicAdapter(
        api_key="anthropic-test-key",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(adapter.generate("claude-sonnet", "Say hello"))

    assert result == "Hello\nworld"
    assert result.usage.prompt_tokens == 13
    assert result.usage.completion_tokens == 7
    assert seen["headers"]["x-api-key"] == "anthropic-test-key"
    assert '"model":"claude-sonnet"' in seen["payload"]


def test_gemini_native_model_discovery_paginates_and_keeps_context_metadata():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.params.get("pageToken") == "next-page":
            return _response(request, {
                "models": [{
                    "name": "models/gemini-pro",
                    "displayName": "Gemini Pro",
                    "inputTokenLimit": 1048576,
                    "outputTokenLimit": 65536,
                    "supportedGenerationMethods": ["generateContent"],
                }]
            })
        return _response(request, {
            "models": [
                {
                    "name": "models/gemini-flash",
                    "displayName": "Gemini Flash",
                    "inputTokenLimit": 1000000,
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-embedding",
                    "supportedGenerationMethods": ["embedContent"],
                },
            ],
            "nextPageToken": "next-page",
        })

    adapter = GeminiAdapter(
        api_key="gemini-test-key",
        transport=httpx.MockTransport(handler),
    )
    models = asyncio.run(adapter.list_models())

    assert [item["name"] for item in models] == ["gemini-flash", "gemini-pro"]
    assert models[0]["context_length"] == 1000000
    assert models[1]["output_token_limit"] == 65536
    assert len(requests) == 2
    assert all(request.headers["x-goog-api-key"] == "gemini-test-key" for request in requests)
    assert all(request.url.path == "/v1beta/models" for request in requests)


def test_gemini_native_generation_normalizes_text_and_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["path"] = request.url.path
        return _response(request, {
            "candidates": [{
                "content": {"parts": [{"text": "Gemini says hello."}]}
            }],
            "usageMetadata": {
                "promptTokenCount": 21,
                "candidatesTokenCount": 9,
                "totalTokenCount": 30,
            },
        })

    adapter = GeminiAdapter(
        api_key="gemini-test-key",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(adapter.generate("models/gemini-2.5-flash", "Say hello"))

    assert result == "Gemini says hello."
    assert result.usage.prompt_tokens == 21
    assert result.usage.completion_tokens == 9
    assert seen["headers"]["x-goog-api-key"] == "gemini-test-key"
    assert seen["path"] == "/v1beta/models/gemini-2.5-flash:generateContent"


@pytest.mark.parametrize("adapter_type", [AnthropicAdapter, GeminiAdapter])
def test_native_adapters_require_user_api_keys(adapter_type):
    adapter = adapter_type()
    with pytest.raises(ModelConnectionError, match="API key is required"):
        asyncio.run(adapter.list_models())
