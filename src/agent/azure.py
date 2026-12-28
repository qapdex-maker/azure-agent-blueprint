"""Production LLM client: Azure OpenAI (v1 API).

This is the cloud path used when deployed (see infra/ + azd up). It is NOT
exercised in local verification because no Azure account is available on the
build host; it is import-guarded so the rest of the codebase stays testable.

Uses the Azure OpenAI v1 pattern:
    OpenAI(base_url="https://<resource>.openai.azure.com/openai/v1/", ...)
API key auth when AZURE_OPENAI_API_KEY is set; otherwise Entra / Managed
Identity via DefaultAzureCredential (scope
https://cognitiveservices.azure.com/.default).
"""
from __future__ import annotations

import os
from typing import List
from urllib.parse import urlparse

from src.agent.base import LLMClient, Message, Tool

_DEFAULT_DEPLOYMENT = "gpt-4.1"
_TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"
_OPENAI_V1_SUFFIXES = ("/openai/v1", "/openai")


def normalize_azure_openai_base_url(endpoint: str) -> str:
    """Normalize any common Azure OpenAI endpoint form to the v1 base URL.

    Accepts:
      * https://<res>.openai.azure.com
      * https://<res>.openai.azure.com/
      * https://<res>.openai.azure.com/openai/v1
      * https://<res>.openai.azure.com/openai/v1/
    Always returns `https://<res>.openai.azure.com/openai/v1/` and never
    produces `/openai/v1/openai/`.
    """
    raw = (endpoint or "").strip()
    if not raw:
        raise ValueError("AZURE_OPENAI_ENDPOINT is required")
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"invalid Azure OpenAI endpoint: {endpoint!r}")

    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = (parsed.path or "").rstrip("/")
    lowered = path.lower()
    changed = True
    while changed and path:
        changed = False
        for suffix in _OPENAI_V1_SUFFIXES:
            if lowered.endswith(suffix):
                path = path[: -len(suffix)].rstrip("/")
                lowered = path.lower()
                changed = True
                break
    # Ignore leftover path segments (query/fragment already dropped by urlparse
    # reconstruction). Resource hosts should be origin + /openai/v1/.
    return f"{origin}/openai/v1/"


class AzureOpenAIClient(LLMClient):
    """Thin wrapper around the official OpenAI SDK pointed at Azure OpenAI v1.

    Wiring matches microsoft/agent-framework + get-started-with-ai-agents:
    managed identity / key from env, tool schemas from `Tool.to_schema()`.
    """

    def __init__(
        self,
        endpoint: str,
        api_key: str | None = None,
        deployment: str = _DEFAULT_DEPLOYMENT,
        api_version: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.base_url = normalize_azure_openai_base_url(endpoint)
        self.api_key = api_key
        self.deployment = deployment or os.environ.get("AZURE_OPENAI_DEPLOYMENT") or _DEFAULT_DEPLOYMENT
        # v1 GA does not require api-version; kept for call-site compatibility.
        self.api_version = api_version
        self._client = None  # lazily imported to avoid hard dependency in tests

    def _resolve_api_key(self):
        key = self.api_key if self.api_key is not None else os.environ.get("AZURE_OPENAI_API_KEY")
        if key:
            return key
        try:
            from azure.identity import (  # type: ignore
                DefaultAzureCredential,
                get_bearer_token_provider,
            )
        except ImportError as e:
            raise RuntimeError(
                "AZURE_OPENAI_API_KEY is not set and azure-identity is not installed; "
                "install with `pip install azure-identity` for Managed Identity / Entra auth."
            ) from e
        return get_bearer_token_provider(DefaultAzureCredential(), _TOKEN_SCOPE)

    def _ensure_client(self):
        if self._client is None:
            try:
                from openai import OpenAI  # type: ignore
            except ImportError as e:
                raise RuntimeError(
                    "openai SDK not installed; install with `pip install openai` "
                    "or use LocalLLM for local runs."
                ) from e
            self._client = OpenAI(
                api_key=self._resolve_api_key(),
                base_url=self.base_url,
            )
        return self._client

    async def complete(self, messages: List[Message], tools: List[Tool]) -> Message:
        client = self._ensure_client()
        completions = client.chat.completions.create(
            model=self.deployment,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            tools=[t.to_schema() for t in tools] if tools else None,
            tool_choice="auto" if tools else None,
        )
        choice = completions.choices[0].message
        return Message(role="assistant", content=choice.content or "")
