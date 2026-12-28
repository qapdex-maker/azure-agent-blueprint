"""Minimal ASGI/HTTP service entry point for the agent container.

In production this exposes the agent over HTTP (port 8000, matches Bicep
ingress targetPort). Uses only stdlib so it runs without extra deps; swap for
FastAPI in a real deployment. Local `python -m src.agent.service` starts it.

Security (aligned with the Idun router conventions):
  * Host allow-list — only loopback + explicitly allowed hosts are served.
    A request to a non-allowed Host gets 403 (prevents DNS-rebinding /
    accidental exposure behind a tunnel). Set ALLOWED_HOSTS to the Container
    Apps FQDN in production.
  * Optional API-key auth — set SERVICE_API_KEY to require a Bearer token
    (or `?key=` query). When unset, the service runs OPEN (local/dev only)
    and logs a warning. Never hardcode a key.
  * Hardened response headers (no-sniff, frame-deny, no-store, CORS opt-in).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from src.agent.base import Agent, Message
from src.agent.localllm import LocalLLM
from src.agent.azure import AzureOpenAIClient
from src.agent.foundry import FoundryClient
from src.tools.builtin import CostLookupTool, RemediationScriptTool, ClockTool


# loopback by default; extend with ALLOWED_HOSTS="host1,host2" (comma-sep)
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"}


def _service_api_key() -> str:
    return os.environ.get("SERVICE_API_KEY") or ""


def _allowed_hosts() -> set[str]:
    allowed = set(_LOOPBACK_HOSTS)
    allowed.update(
        h.strip().lower()
        for h in os.environ.get("ALLOWED_HOSTS", "").split(",")
        if h.strip()
    )
    return allowed


def build_llm():
    """Select the LLM backend from env (no secrets hardcoded).

    Precedence:
      1. FOUNDRY_PROJECT_ENDPOINT set  -> Foundry Agent Service client
      2. AZURE_OPENAI_ENDPOINT set     -> Azure OpenAI client
      3. neither                       -> LocalLLM (local/test)
    API key / token is read from env at call time, never stored in code.
    """
    foundry_ep = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
    aoai_ep = os.environ.get("AZURE_OPENAI_ENDPOINT")
    if foundry_ep:
        return FoundryClient(
            project_endpoint=foundry_ep,
            api_key=os.environ.get("FOUNDRY_API_KEY"),
            agent_id=os.environ.get("FOUNDRY_AGENT_ID"),
            token=os.environ.get("FOUNDRY_TOKEN"),
            api_version=os.environ.get("FOUNDRY_API_VERSION"),
        )
    if aoai_ep:
        return AzureOpenAIClient(
            endpoint=aoai_ep,
            api_key=os.environ.get("AZURE_OPENAI_API_KEY"),
            deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4.1"),
        )
    return LocalLLM()


def build_agent() -> Agent:
    agent = Agent(
        name="blueprint",
        system_prompt="You are the Azure Agent Blueprint service.",
        llm=build_llm(),
        tools=[CostLookupTool(), RemediationScriptTool(), ClockTool()],
    )
    return agent


AGENT = build_agent()


def _send_json(handler, payload, code=200):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _host_allowed(host_header: str) -> bool:
    if not host_header:
        return True  # benign for loopback-only dev servers
    allowed = _allowed_hosts()
    raw = host_header.strip().lower()
    if raw in allowed:
        return True
    # Strip a trailing :port (IPv4 / hostname). Keep bracketed IPv6 intact.
    if raw.startswith("["):
        host = raw.split("]")[0] + "]"
    else:
        host = raw.split(":")[0]
    return host in allowed


def _auth_ok(handler) -> bool:
    """Return True if no key is configured (open/dev) or the request presents
    a valid key via Bearer header or ?key= query."""
    expected = _service_api_key()
    if not expected:
        return True
    auth = handler.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[len("Bearer "):].strip() == expected
    q = parse_qs(urlparse(handler.path).query)
    if q.get("key"):
        return q["key"][0] == expected
    return False


class Handler(BaseHTTPRequestHandler):
    server_version = "AzureAgentBlueprint/1.0"

    def _secured(self) -> bool:
        """Apply host + auth guards. Returns False (and sends the error) if blocked."""
        host = self.headers.get("Host", "")
        if not _host_allowed(host):
            self.send_error(403, "Host not allowed")
            return False
        if not _auth_ok(self):
            self.send_error(401, "Unauthorized - set Authorization: Bearer <SERVICE_API_KEY>")
            return False
        return True

    def do_OPTIONS(self):  # CORS preflight
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self):
        if not self._secured():
            return
        key = _service_api_key()
        _send_json(self, {
            "service": "azure-agent-blueprint",
            "status": "ok",
            "auth": "open" if not key else "required",
            "agent": AGENT.name,
        })

    def do_POST(self):
        if not self._secured():
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception as e:
            _send_json(self, {"error": f"bad request: {e}"}, code=400)
            return
        prompt = body.get("prompt", "")
        if not prompt:
            _send_json(self, {"error": "missing 'prompt'"}, code=400)
            return
        try:
            answer = asyncio.run(AGENT.chat(prompt))
        except Exception as e:  # surface agent errors cleanly, never crash loop
            _send_json(self, {"error": f"{type(e).__name__}: {e}"}, code=500)
            return
        _send_json(self, {"answer": answer})

    def log_message(self, format, *args):
        pass  # silence default logging noise


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    if not _service_api_key():
        print("[service] WARNING: SERVICE_API_KEY not set — running OPEN (local/dev only).")
    print(f"[service] listening on :{port} (hosts: {sorted(_allowed_hosts())})")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
