import asyncio

import pytest

from app.model_adapters import ModelAdapterRegistry, ModelConnectionError
from app.runtime import AgentRuntime
from app.schemas import AgentRecord


class FakeAdapter:
    provider_id = "test-provider"
    display_name = "Test Provider"
    connection_type = "test"
    supports_model_discovery = False
    requires_user_credentials = True
    max_output_chars = 2048

    def __init__(self, output="fake result"):
        self.output = output
        self.calls = []

    async def generate(self, model, prompt, credential=None):
        self.calls.append((model, prompt, credential))
        return self.output


def test_registry_registers_and_resolves_non_ollama_adapter():
    adapter = FakeAdapter()
    registry = ModelAdapterRegistry({"test-provider": adapter})

    assert registry.get("test-provider") is adapter
    descriptor = registry.descriptors()[0]
    assert descriptor.provider_id == "test-provider"
    assert descriptor.display_name == "Test Provider"
    assert descriptor.connection_type == "test"
    assert descriptor.requires_user_credentials is True


def test_registry_rejects_duplicate_and_invalid_provider_ids():
    registry = ModelAdapterRegistry({"test-provider": FakeAdapter()})

    with pytest.raises(ValueError):
        registry.register("test-provider", FakeAdapter())
    with pytest.raises(ValueError):
        registry.register("Test-Provider", FakeAdapter())
    with pytest.raises(TypeError):
        registry.register("broken", object())


def test_registry_reports_unconfigured_provider():
    registry = ModelAdapterRegistry({"test-provider": FakeAdapter()})

    with pytest.raises(ModelConnectionError):
        registry.get("missing-provider")


def test_runtime_uses_injected_adapter_without_constructing_ollama(monkeypatch):
    adapter = FakeAdapter("response from injected provider")

    def unexpected_ollama_init():
        raise AssertionError("Ollama should not be constructed for injected providers")

    monkeypatch.setattr("app.runtime.OllamaAdapter", unexpected_ollama_init)
    runtime = AgentRuntime(adapters={"test-provider": adapter})
    agent = AgentRecord(
        name="Test agent",
        role="General assistant",
        model_provider="test-provider",
        model_name="test-model",
    )

    result = asyncio.run(runtime.execute(agent, "Complete a small task"))

    assert result.status == "completed"
    assert result.output == "response from injected provider"
    assert adapter.calls
    assert adapter.calls[0][0] == "test-model"


def test_runtime_blocks_provider_not_in_registry():
    runtime = AgentRuntime(adapters={"test-provider": FakeAdapter()})
    agent = AgentRecord(
        name="Test agent",
        role="General assistant",
        model_provider="not-configured",
        model_name="test-model",
    )

    result = asyncio.run(runtime.execute(agent, "Complete a small task"))

    assert result.status == "blocked"
    assert "not configured" in result.output


def test_openai_compatible_adapter_discovers_models_and_sends_server_key():
    import httpx

    from app.model_adapters import OpenAICompatibleAdapter

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={"data": [{"id": "local-model"}, {"id": "cloud-model"}]},
        )

    adapter = OpenAICompatibleAdapter(
        base_url="http://model-host:1234/v1",
        api_key="server-secret",
        transport=httpx.MockTransport(handler),
    )
    models = asyncio.run(adapter.list_models())

    assert [item["name"] for item in models] == ["local-model", "cloud-model"]
    assert seen[0].url.path == "/v1/models"
    assert seen[0].headers["Authorization"] == "Bearer server-secret"


def test_openai_compatible_adapter_generates_chat_completion():
    import httpx

    from app.model_adapters import OpenAICompatibleAdapter

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "compatible response"}}]},
        )

    adapter = OpenAICompatibleAdapter(
        base_url="https://provider.example/v1",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    output = asyncio.run(adapter.generate("example-model", "Do the task"))

    assert output == "compatible response"
    assert seen[0].url.path == "/v1/chat/completions"
    assert seen[0].headers["Authorization"] == "Bearer test-key"
    assert seen[0].read()  # request body is present


@pytest.mark.parametrize(
    "base_url",
    [
        "",
        "file:///tmp/model",
        "https:///missing-host",
        "https://user:password@provider.example/v1",
        "https://provider.example/v1?token=secret",
        "https://provider.example/v1#fragment",
    ],
)
def test_openai_compatible_adapter_rejects_unsafe_or_invalid_base_urls(base_url):
    from app.model_adapters import OpenAICompatibleAdapter

    with pytest.raises(ValueError):
        OpenAICompatibleAdapter(base_url=base_url)


def test_runtime_registers_openai_compatible_provider_only_when_configured(monkeypatch):
    from app.runtime import AgentRuntime

    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "http://model-host:1234/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "not-a-real-secret")
    runtime = AgentRuntime()

    descriptor = next(
        item for item in runtime.adapters.descriptors()
        if item.provider_id == "openai-compatible"
    )
    assert descriptor.display_name == "OpenAI-compatible API"
    assert descriptor.supports_model_discovery is True
    assert descriptor.connection_type == "server_configured_api"


def test_openai_compatible_adapter_uses_request_scoped_user_key():
    import httpx

    from app.model_adapters import OpenAICompatibleAdapter

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": "user-model"}]})

    adapter = OpenAICompatibleAdapter(
        base_url="https://provider.example/v1",
        api_key="server-default-key",
        transport=httpx.MockTransport(handler),
    )
    models = asyncio.run(adapter.list_models(credential="user-owned-key"))

    assert [item["name"] for item in models] == ["user-model"]
    assert seen[0].headers["Authorization"] == "Bearer user-owned-key"


def test_runtime_passes_user_credential_to_selected_adapter():
    adapter = FakeAdapter("credential-aware response")
    runtime = AgentRuntime(adapters={"test-provider": adapter})
    agent = AgentRecord(
        name="Credential agent",
        role="General assistant",
        model_provider="test-provider",
        model_name="test-model",
    )

    result = asyncio.run(
        runtime.execute(agent, "Run task", provider_credential="owner-secret")
    )

    assert result.status == "completed"
    assert adapter.calls[0][2] == "owner-secret"


def test_openai_compatible_discovery_has_no_model_count_or_parameter_size_cap():
    import httpx

    from app.model_adapters import OpenAICompatibleAdapter
    from app.schemas import AgentModelUpdate

    model_rows = [
        {"id": f"provider-model-{index}"}
        for index in range(205)
    ]
    model_rows.append({
        "id": "vendor/flagship-405B-instruct",
        "owned_by": "vendor",
        "parameter_size": "405B",
        "context_window": 262144,
    })

    def handler(request):
        return httpx.Response(200, json={"data": model_rows})

    adapter = OpenAICompatibleAdapter(
        base_url="https://provider.example/v1",
        transport=httpx.MockTransport(handler),
    )
    discovered = asyncio.run(adapter.list_models())

    assert len(discovered) == 206
    flagship = next(item for item in discovered if item["name"] == "vendor/flagship-405B-instruct")
    assert flagship["parameter_size"] == "405B"
    assert flagship["context_length"] == 262144
    assert AgentModelUpdate(
        model_provider="openai-compatible",
        model_name="vendor/" + ("very-large-model-" * 12),
    ).model_name.startswith("vendor/")


def test_runtime_prefers_request_scoped_provider_adapter():
    scoped = FakeAdapter("response from this account's endpoint")
    runtime = AgentRuntime(adapters={"configured-provider": FakeAdapter("wrong adapter")})
    agent = AgentRecord(
        name="Scoped agent",
        role="General assistant",
        model_provider="configured-provider",
        model_name="account-model",
    )

    result = asyncio.run(
        runtime.execute(agent, "Run task", provider_adapter=scoped)
    )

    assert result.status == "completed"
    assert result.output == "response from this account's endpoint"
    assert scoped.calls[0][0] == "account-model"


def test_openai_compatible_adapter_supports_x_api_key_and_custom_auth_headers():
    import httpx
    from app.model_adapters import OpenAICompatibleAdapter

    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": "test-model"}]})

    x_api_key = OpenAICompatibleAdapter(
        base_url="https://provider.example/v1", api_key="x-secret",
        auth_mode="api-key-header", transport=httpx.MockTransport(handler),
    )
    asyncio.run(x_api_key.list_models())
    assert seen[-1].headers["x-api-key"] == "x-secret"
    assert "Authorization" not in seen[-1].headers

    custom = OpenAICompatibleAdapter(
        base_url="https://provider.example/v1", api_key="custom-secret",
        auth_mode="custom-header", auth_header_name="X-Client-Token",
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(custom.list_models())
    assert seen[-1].headers["x-client-token"] == "custom-secret"
    assert "Authorization" not in seen[-1].headers


def test_openai_compatible_adapter_requires_custom_header_name():
    from app.model_adapters import OpenAICompatibleAdapter
    with pytest.raises(ValueError):
        OpenAICompatibleAdapter(
            base_url="https://provider.example/v1", api_key="test-key",
            auth_mode="custom-header",
        )
