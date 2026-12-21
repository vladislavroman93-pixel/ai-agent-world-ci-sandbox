"""Best-effort provider detection without transmitting or persisting credentials."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderDetection:
    provider_id: str | None
    display_name: str
    protocol: str
    confidence: str
    needs_endpoint: bool
    suggested_endpoint: str | None
    message: str


def detect_provider_from_key(api_key: str) -> ProviderDetection:
    """Identify only well-known, distinctive key prefixes.

    Unknown or ambiguous keys intentionally fall back to a generic endpoint flow.
    The key itself is never returned, logged, or included in the result.
    """
    if not isinstance(api_key, str):
        raise ValueError("API key must be text.")
    key = api_key.strip()
    if not 8 <= len(key) <= 4096:
        raise ValueError("API key must contain between 8 and 4096 characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in key):
        raise ValueError("API key contains unsupported control characters.")

    if key.startswith("sk-ant-"):
        return ProviderDetection(
            "anthropic", "Anthropic", "anthropic", "high", False, "https://api.anthropic.com",
            "Recognized an Anthropic API key.",
        )
    if key.startswith("AIza"):
        return ProviderDetection(
            "gemini", "Google Gemini", "gemini", "high", False, "https://generativelanguage.googleapis.com",
            "Recognized a Google API key. Confirm that it has Gemini API access.",
        )
    if key.startswith("gsk_"):
        return ProviderDetection(
            "openai-compatible", "Groq", "openai-compatible", "high", False, "https://api.groq.com/openai/v1",
            "Recognized a Groq key and selected its compatible endpoint.",
        )
    if key.startswith("xai-"):
        return ProviderDetection(
            "openai-compatible", "xAI", "openai-compatible", "high", False, "https://api.x.ai/v1",
            "Recognized an xAI key and selected its compatible endpoint.",
        )
    if key.startswith(("sk-proj-", "sk-svcacct-", "sk-")):
        return ProviderDetection(
            "openai-compatible", "OpenAI-compatible API", "openai-compatible",
            "medium", True, None,
            "This key resembles an OpenAI-style key. Confirm the provider and endpoint.",
        )
    return ProviderDetection(
        None, "Other API", "openai-compatible", "unknown", True, None,
        "The key format is not recognized. Add the API endpoint to continue.",
    )
