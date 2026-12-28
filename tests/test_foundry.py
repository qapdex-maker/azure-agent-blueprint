"""Unit tests for FoundryClient URL building and endpoint normalization."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent.foundry import FoundryClient, normalize_foundry_endpoint


BARE = "https://acct.services.ai.azure.com"
PROJECT = "custom-project"
FULL = f"{BARE}/api/projects/{PROJECT}"
AGENT = "demo-agent"


def test_normalize_bare_resource_url():
    base, project = normalize_foundry_endpoint(BARE, project=PROJECT)
    assert base == BARE
    assert project == PROJECT


def test_normalize_full_project_url_extracts_project():
    base, project = normalize_foundry_endpoint(FULL)
    assert base == BARE
    assert project == PROJECT
    assert "/api/projects/" not in base


def test_normalize_full_project_url_with_trailing_slash():
    base, project = normalize_foundry_endpoint(FULL + "/")
    assert base == BARE
    assert project == PROJECT


def test_chat_url_from_bare_base():
    client = FoundryClient(project_endpoint=BARE, project=PROJECT, agent_id=AGENT)
    url = client._chat_url()
    assert url == (
        f"{BARE}/api/projects/{PROJECT}/agents/{AGENT}/"
        "endpoint/protocols/openai/responses?api-version=v1"
    )
    assert url.count("/api/projects/") == 1


def test_chat_url_from_full_project_url_does_not_double_path():
    client = FoundryClient(project_endpoint=FULL, agent_id=AGENT)
    url = client._chat_url()
    assert client.base == BARE
    assert client.project == PROJECT
    assert url.count("/api/projects/") == 1
    assert f"/api/projects/{PROJECT}/" in url
    assert "api-version=v1" in url
    assert "2025-05-15-preview" not in url


def test_default_api_version_is_v1():
    client = FoundryClient(project_endpoint=BARE, project=PROJECT, agent_id=AGENT)
    assert client.api_version == "v1"
    assert client._chat_url().endswith("?api-version=v1")


def test_custom_project_extracted_not_hardcoded_default():
    client = FoundryClient(
        project_endpoint="https://other.services.ai.azure.com/api/projects/extracted-proj",
        agent_id=AGENT,
    )
    assert client.project == "extracted-proj"
    assert "qmfi-research-project" not in client._chat_url()
