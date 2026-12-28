"""Unit tests for Azure OpenAI v1 base_url normalization."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent.azure import AzureOpenAIClient, normalize_azure_openai_base_url


HOST = "https://res.openai.azure.com"
EXPECTED = "https://res.openai.azure.com/openai/v1/"


def test_normalize_bare_host():
    assert normalize_azure_openai_base_url(HOST) == EXPECTED


def test_normalize_bare_host_trailing_slash():
    assert normalize_azure_openai_base_url(HOST + "/") == EXPECTED


def test_normalize_openai_v1_without_trailing_slash():
    assert normalize_azure_openai_base_url(HOST + "/openai/v1") == EXPECTED


def test_normalize_openai_v1_with_trailing_slash():
    assert normalize_azure_openai_base_url(HOST + "/openai/v1/") == EXPECTED


def test_normalize_never_doubles_openai_path():
    for raw in (HOST, HOST + "/", HOST + "/openai/v1", HOST + "/openai/v1/"):
        got = normalize_azure_openai_base_url(raw)
        assert got == EXPECTED
        assert "/openai/v1/openai/" not in got
        assert got.count("/openai/") == 1


def test_client_stores_normalized_base_url():
    for raw in (HOST, HOST + "/", HOST + "/openai/v1", HOST + "/openai/v1/"):
        client = AzureOpenAIClient(endpoint=raw, api_key="test-key")
        assert client.base_url == EXPECTED
        assert client.deployment == "gpt-4.1"


def test_client_honors_deployment_override():
    client = AzureOpenAIClient(
        endpoint=HOST, api_key="test-key", deployment="gpt-4.1-mini"
    )
    assert client.deployment == "gpt-4.1-mini"
