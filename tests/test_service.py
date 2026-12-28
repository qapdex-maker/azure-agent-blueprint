"""HTTP endpoint tests for src.agent.service (stdlib server)."""
from __future__ import annotations

import json
import os
import sys
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import after sys.path is set. Cloud env vars must be unset so LocalLLM is used.
os.environ.pop("FOUNDRY_PROJECT_ENDPOINT", None)
os.environ.pop("AZURE_OPENAI_ENDPOINT", None)
os.environ.pop("SERVICE_API_KEY", None)
os.environ.pop("ALLOWED_HOSTS", None)

from src.agent import service as service_mod  # noqa: E402
from src.agent.localllm import LocalLLM  # noqa: E402


@pytest.fixture
def httpd():
    # Rebuild agent so tests stay on LocalLLM even if env leaked.
    service_mod.AGENT = service_mod.build_agent()
    assert isinstance(service_mod.AGENT.llm, LocalLLM)
    server = ThreadingHTTPServer(("127.0.0.1", 0), service_mod.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _conn(httpd) -> HTTPConnection:
    host, port = httpd.server_address[:2]
    return HTTPConnection(host, port, timeout=5)


def _request(httpd, method, path="/", body=None, headers=None):
    conn = _conn(httpd)
    hdrs = {"Host": "127.0.0.1"}
    if headers:
        hdrs.update(headers)
    payload = None
    if body is not None:
        payload = body if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
        hdrs["Content-Length"] = str(len(payload))
    conn.request(method, path, body=payload, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


def test_get_root_ok(httpd):
    status, data = _request(httpd, "GET", "/")
    assert status == 200
    payload = json.loads(data)
    assert payload["status"] == "ok"
    assert payload["service"] == "azure-agent-blueprint"


def test_post_root_ok(httpd):
    status, data = _request(httpd, "POST", "/", body={"prompt": "hello"})
    assert status == 200
    payload = json.loads(data)
    assert "hello" in payload["answer"]


def test_post_bad_json_400(httpd):
    status, data = _request(httpd, "POST", "/", body=b"{not-json")
    assert status == 400
    payload = json.loads(data)
    assert "error" in payload


def test_host_allow_list_403(httpd, monkeypatch):
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    status, _ = _request(httpd, "GET", "/", headers={"Host": "evil.example"})
    assert status == 403


def test_allowed_hosts_accepts_container_apps_fqdn(httpd, monkeypatch):
    fqdn = "azure-agent-blueprint-dev-ca.example.azurecontainerapps.io"
    monkeypatch.setenv("ALLOWED_HOSTS", fqdn)
    status, data = _request(httpd, "GET", "/", headers={"Host": fqdn})
    assert status == 200
    payload = json.loads(data)
    assert payload["status"] == "ok"


def test_service_api_key_401_without_credentials(httpd, monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "secret-test-key")
    status, _ = _request(httpd, "GET", "/")
    assert status == 401


def test_service_api_key_200_with_bearer(httpd, monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "secret-test-key")
    status, data = _request(
        httpd,
        "GET",
        "/",
        headers={"Authorization": "Bearer secret-test-key"},
    )
    assert status == 200
    payload = json.loads(data)
    assert payload["auth"] == "required"


def test_service_api_key_200_with_query(httpd, monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "secret-test-key")
    status, data = _request(httpd, "GET", "/?key=secret-test-key")
    assert status == 200
    payload = json.loads(data)
    assert payload["status"] == "ok"
