from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import httpx


class ModelConnectionError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    @property
    def total_tokens(self) -> int | None:
        if self.prompt_tokens is None and self.completion_tokens is None:
            return None
        return (self.prompt_tokens or 0) + (self.completion_tokens or 0)


class GenerationOutput(str):
    """String-compatible model output carrying optional provider-reported usage."""

    def __new__(cls, value: str, usage: ModelUsage | None = None):
        instance = super().__new__(cls, value)
        instance.usage = usage or ModelUsage()
        return instance


def _non_negative_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class ModelAdapter(Protocol):
    """Common contract implemented by every model provider."""

    provider_id: str
    max_output_chars: int

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        ...


@dataclass(frozen=True)
class ProviderDescriptor:
    provider_id: str
    display_name: str
    connection_type: str
    supports_model_discovery: bool
    requires_user_credentials: bool = False


class ModelAdapterRegistry:
    """Explicit allow-list of adapters configured by trusted application code.

    User-controlled endpoints and credentials are deliberately not registered here.
    Per-user OpenAI-compatible endpoints use request-scoped adapters after ownership
    and outbound-network policy checks; only trusted built-in adapters live here.
    """

    def __init__(self, adapters: dict[str, ModelAdapter] | None = None) -> None:
        self._adapters: dict[str, ModelAdapter] = {}
        for provider_id, adapter in (adapters or {}).items():
            self.register(provider_id, adapter)

    def register(self, provider_id: str, adapter: ModelAdapter) -> None:
        if not isinstance(provider_id, str):
            raise TypeError("Provider IDs must be strings")
        normalized = provider_id.strip().lower()
        if not normalized or normalized != provider_id:
            raise ValueError("Provider IDs must be non-empty lowercase identifiers")
        if normalized in self._adapters:
            raise ValueError(f"Provider '{normalized}' is already registered")
        if not callable(getattr(adapter, "generate", None)):
            raise TypeError("A model adapter must implement generate(model, prompt)")
        max_output_chars = getattr(adapter, "max_output_chars", None)
        if not isinstance(max_output_chars, int) or max_output_chars < 1:
            raise TypeError("A model adapter must define a positive max_output_chars")
        self._adapters[normalized] = adapter

    def get(self, provider_id: str) -> ModelAdapter:
        normalized = provider_id.strip().lower() if isinstance(provider_id, str) else ""
        adapter = self._adapters.get(normalized)
        if adapter is None:
            raise ModelConnectionError(
                f"Model provider '{provider_id}' is not configured on this server."
            )
        return adapter

    def descriptors(self) -> list[ProviderDescriptor]:
        descriptors = []
        for provider_id, adapter in self._adapters.items():
            descriptors.append(
                ProviderDescriptor(
                    provider_id=provider_id,
                    display_name=getattr(adapter, "display_name", provider_id.title()),
                    connection_type=getattr(adapter, "connection_type", "server_configured"),
                    supports_model_discovery=bool(
                        getattr(adapter, "supports_model_discovery", False)
                    ),
                    requires_user_credentials=bool(
                        getattr(adapter, "requires_user_credentials", False)
                    ),
                )
            )
        return descriptors


class OllamaAdapter:
    """Ollama adapter. Its base URL is server-configured, never user-supplied."""

    provider_id = "ollama"
    display_name = "Ollama"
    connection_type = "local_runtime"
    supports_model_discovery = True

    def __init__(self) -> None:
        self.base_url = os.getenv(
            "OLLAMA_BASE_URL", "http://127.0.0.1:11434"
        ).rstrip("/")
        self.timeout = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "90"))
        if not 5 <= self.timeout <= 600:
            raise ValueError("OLLAMA_TIMEOUT_SECONDS must be between 5 and 600")
        self.max_output_chars = int(os.getenv("OLLAMA_MAX_OUTPUT_CHARS", "50000"))
        if not 1000 <= self.max_output_chars <= 200000:
            raise ValueError("OLLAMA_MAX_OUTPUT_CHARS must be between 1000 and 200000")

    async def list_models(self, credential: str | None = None) -> list[dict[str, object]]:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ValueError("Unexpected Ollama model-list payload")
                models = data.get("models", [])
                if not isinstance(models, list):
                    raise ValueError("Unexpected Ollama model-list payload")
                discovered: list[dict[str, object]] = []
                for item in models:
                    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                        continue
                    details = item.get("details")
                    details = details if isinstance(details, dict) else {}
                    model: dict[str, object] = {"name": item["name"]}
                    size_bytes = _non_negative_int(item.get("size"))
                    if size_bytes is not None:
                        model["size_bytes"] = size_bytes
                    parameter_size = details.get("parameter_size")
                    if isinstance(parameter_size, str) and parameter_size:
                        model["parameter_size"] = parameter_size[:40]
                    quantization = details.get("quantization_level")
                    if isinstance(quantization, str) and quantization:
                        model["quantization"] = quantization[:40]
                    family = details.get("family")
                    if isinstance(family, str) and family:
                        model["family"] = family[:40]
                    discovered.append(model)
                return discovered
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelConnectionError(
                "Ollama is unavailable or returned an invalid response. "
                "Check that it is running and OLLAMA_BASE_URL is correct."
            ) from exc

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        try:
            timeout = httpx.Timeout(self.timeout, connect=min(5.0, self.timeout))
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json={"model": model, "prompt": prompt, "stream": False},
                )
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("response"), str):
                    raise ModelConnectionError(
                        "Ollama returned an unexpected response."
                    )
                output = data["response"]
                if len(output) > self.max_output_chars:
                    marker = "\n[Output truncated at configured safety limit.]"
                    output = output[: self.max_output_chars - len(marker)] + marker
                usage = ModelUsage(
                    prompt_tokens=_non_negative_int(data.get("prompt_eval_count")),
                    completion_tokens=_non_negative_int(data.get("eval_count")),
                )
                return GenerationOutput(output, usage)
        except httpx.HTTPError as exc:
            raise ModelConnectionError(
                "Model request failed. Check Ollama and the selected model."
            ) from exc
        except ValueError as exc:
            raise ModelConnectionError(
                "Ollama returned invalid JSON. Check the Ollama service response."
            ) from exc


class OpenAICompatibleAdapter:
    """OpenAI-compatible chat-completions endpoint.

    Built-in instances use trusted server configuration. Custom per-user instances
    are constructed only after owner checks and are given the SSRF-safe transport.
    """

    provider_id = "openai-compatible"
    display_name = "OpenAI-compatible API"
    connection_type = "server_configured_api"
    supports_model_discovery = True

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        auth_mode: str = "bearer",
        auth_header_name: str | None = None,
    ) -> None:
        from urllib.parse import urlsplit

        configured_url = base_url if base_url is not None else os.getenv(
            "OPENAI_COMPATIBLE_BASE_URL", ""
        )
        self.base_url = configured_url.strip().rstrip("/")
        parsed = urlsplit(self.base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "OPENAI_COMPATIBLE_BASE_URL must be an absolute HTTP(S) URL "
                "without embedded credentials, query or fragment."
            )
        self.api_key = api_key if api_key is not None else os.getenv(
            "OPENAI_COMPATIBLE_API_KEY", ""
        )
        if auth_mode not in {"bearer", "api-key-header", "custom-header"}:
            raise ValueError("Unsupported API authentication mode.")
        if auth_mode == "custom-header" and not auth_header_name:
            raise ValueError("A custom authentication header name is required.")
        self.auth_mode = auth_mode
        self.auth_header_name = auth_header_name or "x-api-key"
        self.timeout = float(os.getenv("OPENAI_COMPATIBLE_TIMEOUT_SECONDS", "90"))
        if not 5 <= self.timeout <= 600:
            raise ValueError(
                "OPENAI_COMPATIBLE_TIMEOUT_SECONDS must be between 5 and 600"
            )
        self.max_output_chars = int(
            os.getenv("OPENAI_COMPATIBLE_MAX_OUTPUT_CHARS", "50000")
        )
        if not 1000 <= self.max_output_chars <= 200000:
            raise ValueError(
                "OPENAI_COMPATIBLE_MAX_OUTPUT_CHARS must be between 1000 and 200000"
            )
        self._transport = transport

    def _headers(self, credential: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        api_key = credential if credential is not None else self.api_key
        if api_key:
            if self.auth_mode == "bearer":
                headers["Authorization"] = f"Bearer {api_key}"
            elif self.auth_mode == "api-key-header":
                headers["x-api-key"] = api_key
            else:
                headers[self.auth_header_name] = api_key
        return headers

    async def list_models(self, credential: str | None = None) -> list[dict[str, object]]:
        try:
            async with httpx.AsyncClient(
                timeout=5.0,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.get(
                    f"{self.base_url}/models",
                    headers=self._headers(credential),
                )
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                    raise ValueError("Unexpected model-list response")
                models = []
                for item in data["data"]:
                    if isinstance(item, dict):
                        model_id = item.get("id")
                        if isinstance(model_id, str) and model_id and len(model_id) <= 512:
                            model: dict[str, object] = {"name": model_id}
                            owned_by = item.get("owned_by")
                            if isinstance(owned_by, str) and owned_by:
                                model["owned_by"] = owned_by[:120]
                            for key in ("parameter_size", "size", "quantization"):
                                value = item.get(key)
                                if isinstance(value, str) and value:
                                    model[key] = value[:80]
                            for key in ("context_length", "context_window"):
                                value = _non_negative_int(item.get(key))
                                if value is not None:
                                    model["context_length"] = value
                                    break
                            models.append(model)
                return models
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelConnectionError(
                "The configured OpenAI-compatible provider is unavailable or "
                "returned an invalid model list. Check the server configuration."
            ) from exc

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        try:
            timeout = httpx.Timeout(self.timeout, connect=min(5.0, self.timeout))
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(credential),
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "stream": False,
                        "max_tokens": 2048,
                    },
                )
                response.raise_for_status()
                data = response.json()
                choices = data.get("choices") if isinstance(data, dict) else None
                if not isinstance(choices, list) or not choices:
                    raise ModelConnectionError(
                        "The configured provider returned no chat completion."
                    )
                message = choices[0].get("message") if isinstance(choices[0], dict) else None
                output = message.get("content") if isinstance(message, dict) else None
                if not isinstance(output, str):
                    raise ModelConnectionError(
                        "The configured provider returned an unsupported response format."
                    )
                if len(output) > self.max_output_chars:
                    marker = "\n[Output truncated at configured safety limit.]"
                    output = output[: self.max_output_chars - len(marker)] + marker
                usage_data = data.get("usage") if isinstance(data, dict) else None
                usage_data = usage_data if isinstance(usage_data, dict) else {}
                usage = ModelUsage(
                    prompt_tokens=_non_negative_int(usage_data.get("prompt_tokens")),
                    completion_tokens=_non_negative_int(usage_data.get("completion_tokens")),
                )
                return GenerationOutput(output, usage)
        except httpx.HTTPError as exc:
            raise ModelConnectionError(
                "The configured OpenAI-compatible model request failed. "
                "Check provider availability and server-side credentials."
            ) from exc
        except ValueError as exc:
            raise ModelConnectionError(
                "The configured provider returned invalid JSON."
            ) from exc



class AnthropicAdapter:
    """Native Anthropic Messages API adapter; credentials are request/connection scoped."""

    provider_id = "anthropic"
    display_name = "Anthropic"
    connection_type = "native_api"
    supports_model_discovery = True
    requires_user_credentials = True

    def __init__(
        self,
        api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = "https://api.anthropic.com"
        self.api_key = api_key
        self._transport = transport
        self.timeout = float(os.getenv("ANTHROPIC_TIMEOUT_SECONDS", "90"))
        if not 5 <= self.timeout <= 600:
            raise ValueError("ANTHROPIC_TIMEOUT_SECONDS must be between 5 and 600")
        self.max_output_chars = int(os.getenv("ANTHROPIC_MAX_OUTPUT_CHARS", "50000"))
        if not 1000 <= self.max_output_chars <= 200000:
            raise ValueError("ANTHROPIC_MAX_OUTPUT_CHARS must be between 1000 and 200000")

    def _headers(self, credential: str | None = None) -> dict[str, str]:
        api_key = credential if credential is not None else self.api_key
        if not api_key:
            raise ModelConnectionError("An Anthropic API key is required for this connection.")
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }

    async def list_models(self, credential: str | None = None) -> list[dict[str, object]]:
        headers = self._headers(credential)
        models: list[dict[str, object]] = []
        after_id: str | None = None
        seen_cursors: set[str] = set()
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                for _ in range(1000):
                    params: dict[str, object] = {"limit": 1000}
                    if after_id:
                        params["after_id"] = after_id
                    response = await client.get(
                        f"{self.base_url}/v1/models",
                        headers=headers,
                        params=params,
                    )
                    response.raise_for_status()
                    data = response.json()
                    items = data.get("data") if isinstance(data, dict) else None
                    if not isinstance(items, list):
                        raise ValueError("Unexpected Anthropic model-list response")
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        model_id = item.get("id")
                        if not isinstance(model_id, str) or not model_id or len(model_id) > 512:
                            continue
                        model: dict[str, object] = {"name": model_id}
                        display_name = item.get("display_name")
                        if isinstance(display_name, str) and display_name:
                            model["display_name"] = display_name[:160]
                        models.append(model)
                    has_more = data.get("has_more") is True
                    next_cursor = data.get("last_id")
                    if not has_more:
                        return models
                    if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
                        raise ValueError("Anthropic model pagination returned an invalid cursor")
                    seen_cursors.add(next_cursor)
                    after_id = next_cursor
            raise ValueError("Anthropic model catalog exceeded the safe pagination limit")
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelConnectionError(
                "Anthropic model discovery failed. Check the API key and provider availability."
            ) from exc

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        try:
            timeout = httpx.Timeout(self.timeout, connect=min(5.0, self.timeout))
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(credential),
                    json={
                        "model": model,
                        "max_tokens": 2048,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                response.raise_for_status()
                data = response.json()
                blocks = data.get("content") if isinstance(data, dict) else None
                if not isinstance(blocks, list):
                    raise ModelConnectionError("Anthropic returned an unsupported message format.")
                output = "\n".join(
                    block["text"] for block in blocks
                    if isinstance(block, dict) and block.get("type") == "text"
                    and isinstance(block.get("text"), str)
                )
                if not output:
                    raise ModelConnectionError("Anthropic returned no text content.")
                if len(output) > self.max_output_chars:
                    marker = "\n[Output truncated at configured safety limit.]"
                    output = output[: self.max_output_chars - len(marker)] + marker
                usage_data = data.get("usage") if isinstance(data, dict) else None
                usage_data = usage_data if isinstance(usage_data, dict) else {}
                usage = ModelUsage(
                    prompt_tokens=_non_negative_int(usage_data.get("input_tokens")),
                    completion_tokens=_non_negative_int(usage_data.get("output_tokens")),
                )
                return GenerationOutput(output, usage)
        except httpx.HTTPError as exc:
            raise ModelConnectionError(
                "Anthropic generation failed. Check the selected model, API key and account access."
            ) from exc
        except ValueError as exc:
            raise ModelConnectionError("Anthropic returned invalid JSON.") from exc


class GeminiAdapter:
    """Native Google Gemini generateContent API adapter."""

    provider_id = "gemini"
    display_name = "Google Gemini"
    connection_type = "native_api"
    supports_model_discovery = True
    requires_user_credentials = True

    def __init__(
        self,
        api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = "https://generativelanguage.googleapis.com"
        self.api_key = api_key
        self._transport = transport
        self.timeout = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "90"))
        if not 5 <= self.timeout <= 600:
            raise ValueError("GEMINI_TIMEOUT_SECONDS must be between 5 and 600")
        self.max_output_chars = int(os.getenv("GEMINI_MAX_OUTPUT_CHARS", "50000"))
        if not 1000 <= self.max_output_chars <= 200000:
            raise ValueError("GEMINI_MAX_OUTPUT_CHARS must be between 1000 and 200000")

    def _headers(self, credential: str | None = None) -> dict[str, str]:
        api_key = credential if credential is not None else self.api_key
        if not api_key:
            raise ModelConnectionError("A Google Gemini API key is required for this connection.")
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }

    async def list_models(self, credential: str | None = None) -> list[dict[str, object]]:
        headers = self._headers(credential)
        models: list[dict[str, object]] = []
        page_token: str | None = None
        seen_cursors: set[str] = set()
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                for _ in range(1000):
                    params: dict[str, object] = {"pageSize": 1000}
                    if page_token:
                        params["pageToken"] = page_token
                    response = await client.get(
                        f"{self.base_url}/v1beta/models",
                        headers=headers,
                        params=params,
                    )
                    response.raise_for_status()
                    data = response.json()
                    items = data.get("models") if isinstance(data, dict) else None
                    if not isinstance(items, list):
                        raise ValueError("Unexpected Gemini model-list response")
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        raw_name = item.get("name")
                        if not isinstance(raw_name, str) or not raw_name.startswith("models/"):
                            continue
                        model_id = raw_name.removeprefix("models/")
                        if not model_id or len(model_id) > 512:
                            continue
                        methods = item.get("supportedGenerationMethods")
                        if isinstance(methods, list) and "generateContent" not in methods:
                            continue
                        model: dict[str, object] = {"name": model_id}
                        display_name = item.get("displayName")
                        if isinstance(display_name, str) and display_name:
                            model["display_name"] = display_name[:160]
                        input_limit = _non_negative_int(item.get("inputTokenLimit"))
                        output_limit = _non_negative_int(item.get("outputTokenLimit"))
                        if input_limit is not None:
                            model["context_length"] = input_limit
                        if output_limit is not None:
                            model["output_token_limit"] = output_limit
                        if isinstance(methods, list):
                            model["capabilities"] = [
                                value[:80] for value in methods
                                if isinstance(value, str) and value
                            ]
                        models.append(model)
                    next_token = data.get("nextPageToken")
                    if not next_token:
                        return models
                    if not isinstance(next_token, str) or next_token in seen_cursors:
                        raise ValueError("Gemini model pagination returned an invalid cursor")
                    seen_cursors.add(next_token)
                    page_token = next_token
            raise ValueError("Gemini model catalog exceeded the safe pagination limit")
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelConnectionError(
                "Gemini model discovery failed. Check the API key and provider availability."
            ) from exc

    async def generate(self, model: str, prompt: str, credential: str | None = None) -> str:
        from urllib.parse import quote

        model_id = model.removeprefix("models/")
        if not model_id or len(model_id) > 512:
            raise ModelConnectionError("The selected Gemini model identifier is invalid.")
        encoded_model = quote(model_id, safe="-._~")
        try:
            timeout = httpx.Timeout(self.timeout, connect=min(5.0, self.timeout))
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/v1beta/models/{encoded_model}:generateContent",
                    headers=self._headers(credential),
                    json={
                        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                        "generationConfig": {"maxOutputTokens": 2048},
                    },
                )
                response.raise_for_status()
                data = response.json()
                candidates = data.get("candidates") if isinstance(data, dict) else None
                if not isinstance(candidates, list) or not candidates:
                    raise ModelConnectionError(
                        "Gemini returned no candidate. The request may have been blocked by safety settings."
                    )
                content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
                parts = content.get("parts") if isinstance(content, dict) else None
                if not isinstance(parts, list):
                    raise ModelConnectionError("Gemini returned an unsupported content format.")
                output = "\n".join(
                    part["text"] for part in parts
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                )
                if not output:
                    raise ModelConnectionError("Gemini returned no text content.")
                if len(output) > self.max_output_chars:
                    marker = "\n[Output truncated at configured safety limit.]"
                    output = output[: self.max_output_chars - len(marker)] + marker
                usage_data = data.get("usageMetadata") if isinstance(data, dict) else None
                usage_data = usage_data if isinstance(usage_data, dict) else {}
                usage = ModelUsage(
                    prompt_tokens=_non_negative_int(usage_data.get("promptTokenCount")),
                    completion_tokens=_non_negative_int(usage_data.get("candidatesTokenCount")),
                )
                return GenerationOutput(output, usage)
        except httpx.HTTPError as exc:
            raise ModelConnectionError(
                "Gemini generation failed. Check the selected model, API key and account access."
            ) from exc
        except ValueError as exc:
            raise ModelConnectionError("Gemini returned invalid JSON.") from exc
