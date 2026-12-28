"""Foundry Agent Service client (Azure AI Foundry project endpoint).

Targets the Foundry Agent Service OpenAI-compatible protocols exposed under
an AI Foundry project, e.g.:
    https://<project-resource>.services.ai.azure.com/api/projects/<project>

This client mirrors the `AzureOpenAIClient` interface (same `complete()`
contract) so it can be dropped into any Agent as the LLM backend.

Shape is kept 1:1 with the verified `idun-sdk` request
(`idun/client.py`, live-verified against qmfi-research-project on
2026-07-25 / 2026-08-03). The Agent owns its own capabilities, so the
request is intentionally minimal:

    POST {base}/api/projects/{project}/agents/{agent}/
         endpoint/protocols/openai/responses?api-version={ver}
    body: {"model": "model-router", "input": "<prompt string>",
           "max_output_tokens": N}
    auth: Entra Bearer token (FOUNDRY_TOKEN), scope https://ai.azure.com/.default

Key constraints (deviations here -> HTTP 400 invalid_payload):
  * `model` MUST be the literal "model-router" (the agent id is in the URL).
  * NO `tools` key — the agent exposes web_search / memory_search itself.
  * `input` may be a string (single-turn) or a list of message dicts
    (multi-turn); both are verified-live. We send a string for the single
    Agent.chat() turn and keep a list path available for orchestration.

Auth: Foundry Agent Service uses **Entra ID** (Bearer token from
`az account get-access-token` / `azure-identity`), NOT an api-key, for the
project endpoint. Provide the token via `FOUNDRY_TOKEN`, let `azure-identity`
resolve it, or shell out to `az` on a host where it is installed.
No client secret is hardcoded; all creds come from env / managed identity.
"""
from __future__ import annotations

import os
import time
from typing import List, Optional, Tuple
from urllib.parse import urlparse

from src.agent.base import LLMClient, Message, Tool

_TOKEN_RESOURCE = "https://ai.azure.com/.default"  # Entra scope for Foundry

# Optional local defaults; URL / constructor / env always win when provided.
_DEFAULT_BASE = "https://qmfi-research-project-resource.services.ai.azure.com"
_DEFAULT_PROJECT = "qmfi-research-project"
_DEFAULT_AGENT = "NatureLM-Idun-5-MoE"
_DEFAULT_API_VERSION = "v1"
_RETRYABLE = {500, 502, 503, 429}
_PROJECTS_MARKER = "/api/projects/"


def normalize_foundry_endpoint(
    endpoint: str,
    project: Optional[str] = None,
) -> Tuple[str, str]:
    """Return (resource_base, project_name) from a bare or project URL.

    Accepts both:
      * https://<account>.services.ai.azure.com
      * https://<account>.services.ai.azure.com/api/projects/<project>
    Never leaves `/api/projects/{project}` on the base, so callers can append
    that path once without doubling it. Project name is taken from an explicit
    `project` argument, then from the URL, then FOUNDRY_PROJECT, then the
    local default.
    """
    raw = (endpoint or "").strip()
    if not raw:
        raw = _DEFAULT_BASE
    raw = raw.rstrip("/")

    extracted: Optional[str] = None
    base = raw
    marker_at = raw.lower().find(_PROJECTS_MARKER)
    if marker_at != -1:
        base = raw[:marker_at].rstrip("/")
        rest = raw[marker_at + len(_PROJECTS_MARKER) :]
        extracted = rest.split("/")[0].split("?")[0].strip() or None

    resolved = (
        (project.strip() if project else None)
        or extracted
        or (os.environ.get("FOUNDRY_PROJECT") or "").strip()
        or _DEFAULT_PROJECT
    )
    # Drop a trailing slash and any accidental scheme-less input leftovers.
    parsed = urlparse(base if "://" in base else f"https://{base}")
    if parsed.scheme and parsed.netloc:
        base = f"{parsed.scheme}://{parsed.netloc}"
    return base.rstrip("/"), resolved


class FoundryClient(LLMClient):
    """Async client for Azure AI Foundry Agent Service (OpenAI responses protocol)."""

    def __init__(
        self,
        project_endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        agent_id: Optional[str] = None,
        token: Optional[str] = None,
        api_version: Optional[str] = None,
        base: Optional[str] = None,
        project: Optional[str] = None,
        max_output_tokens: int = 4096,
        timeout: float = 120.0,
    ) -> None:
        # Accept either explicit base/project (idun-sdk style) or the
        # blueprint's `project_endpoint` (bare resource URL or full project URL).
        endpoint = base or project_endpoint or os.environ.get("FOUNDRY_PROJECT_ENDPOINT") or _DEFAULT_BASE
        self.base, self.project = normalize_foundry_endpoint(endpoint, project=project)
        self.agent_id = agent_id or os.environ.get("FOUNDRY_AGENT_ID") or _DEFAULT_AGENT
        self.api_version = (
            api_version or os.environ.get("FOUNDRY_API_VERSION") or _DEFAULT_API_VERSION
        )
        self.api_key = api_key
        self.max_output_tokens = max_output_tokens
        self.timeout = timeout
        self._token = token
        self._client = None

    # --- httpx client (import-guarded) -----------------------------------
    def _ensure_client(self):
        if self._client is None:
            try:
                import httpx  # type: ignore
            except ImportError as e:
                raise RuntimeError(
                    "httpx not installed; `pip install httpx` (already in requirements)."
                ) from e
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    def _chat_url(self) -> str:
        if not self.agent_id:
            raise ValueError(
                "FOUNDRY_AGENT_ID (or agent_id=) required for the responses protocol"
            )
        # base is e.g. https://<resource>.services.ai.azure.com
        url = (
            f"{self.base}/api/projects/{self.project}/"
            f"agents/{self.agent_id}/endpoint/protocols/openai/responses"
        )
        if self.api_version:
            url += f"?api-version={self.api_version}"
        return url

    # --- token resolution ------------------------------------------------
    def _resolve_token(self) -> Optional[str]:
        if self._token:
            return self._token
        env_tok = os.environ.get("FOUNDRY_TOKEN")
        if env_tok:
            return env_tok
        # azure-identity device-code / DefaultAzureCredential
        try:
            from azure.identity import DefaultAzureCredential  # type: ignore
            return DefaultAzureCredential().get_token(_TOKEN_RESOURCE).token
        except Exception:
            pass
        # fall back to az CLI on a host where it is available
        import subprocess
        try:
            out = subprocess.run(
                ["az", "account", "get-access-token",
                 "--resource", _TOKEN_RESOURCE, "--query", "accessToken",
                 "-o", "tsv"],
                capture_output=True, text=True, timeout=30,
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
        return None

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["api-key"] = self.api_key
        else:
            tok = self._resolve_token()
            if tok:
                h["Authorization"] = f"Bearer {tok}"
        return h

    # --- payload (verified idun-sdk shape) -------------------------------
    def _build_payload(self, prompt_text: str) -> dict:
        """Minimal, verified-working Foundry request.

        `model` is the literal 'model-router'; NO `tools` key (agent owns
        capabilities); `input` is the prompt string; `max_output_tokens` set.
        """
        return {
            "model": "model-router",
            "input": prompt_text,
            "max_output_tokens": self.max_output_tokens,
        }

    @staticmethod
    def _messages_to_prompt(messages: List[Message]) -> str:
        """Flatten the agent history into a single prompt string.

        The Foundry agent keeps no client-side tool loop — it returns its own
        reasoning + web_search steps in `output[]`. We send the full turn as a
        string (verified-live single-turn shape). Role labels are kept so the
        agent can see the conversation flow.
        """
        parts = []
        for m in messages:
            role = m.role
            if role == "system":
                parts.append(f"[system] {m.content}")
            elif role == "user":
                parts.append(m.content)
            elif role == "assistant":
                parts.append(f"[assistant] {m.content}")
            elif role == "tool":
                parts.append(f"[tool:{m.name or 'tool'}] {m.content}")
            else:
                parts.append(m.content)
        return "\n\n".join(p for p in parts if p)

    # --- response parsing (idun-sdk _normalize_output) ------------------
    @staticmethod
    def _normalize_output(data: dict) -> dict:
        """Convert Foundry Responses output[] into (text, steps).

        Returns {"text": str, "steps": List[dict]}. The agent emits native
        blocks: `message` (assistant reasoning/text), `web_search_call`
        (tool usage), etc. We surface them as steps so the orchestration
        layer can render a visible tool-agent trace.
        """
        text = ""
        steps: List[dict] = []
        for o in data.get("output", []):
            otype = o.get("type")
            if otype == "message":
                role = o.get("role")
                body = "".join(
                    c.get("text", "") for c in o.get("content", [])
                    if c.get("type") in ("output_text", "input_text")
                )
                if body:
                    if role == "assistant":
                        text += body + "\n\n"
                        steps.append({"kind": "reasoning", "text": body})
                    else:
                        steps.append({"kind": "message", "text": body})
            elif otype == "web_search_call":
                action = o.get("action") or {}
                q = action.get("query") or ""
                if action.get("queries"):
                    q = action["queries"][0]
                steps.append({
                    "kind": "tool", "tool": "web_search",
                    "query": q, "status": o.get("status", "unknown"),
                    "id": o.get("id", ""),
                })
                if o.get("status") == "completed" and o.get("output"):
                    # some agents nest a summary in output[]; append as context
                    for sub in o.get("output", []):
                        t = sub.get("text") or sub.get("body") or ""
                        if t:
                            steps.append({"kind": "message", "text": t})
            # ignore other block types (e.g. reasoning items) but keep text
            elif otype == "reasoning":
                t = o.get("text") or ""
                if t:
                    steps.append({"kind": "reasoning", "text": t})
        return {"text": text.strip(), "steps": steps}

    # --- network (retry on transient 5xx / 429) --------------------------
    async def complete(self, messages: List[Message], tools: List[Tool]) -> Message:
        """Run a single Foundry completion.

        `tools` is intentionally IGNORED: the Foundry agent owns its own
        capabilities (web_search / memory_search) and rejects a `tools` key
        with HTTP 400. The agent history (which may include prior tool
        messages) is flattened into the prompt string.
        """
        client = self._ensure_client()
        prompt = self._messages_to_prompt(messages)
        payload = self._build_payload(prompt)

        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                resp = await client.post(
                    self._chat_url(), headers=self._headers(), json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                parsed = self._normalize_output(data)
                # Return the assistant message; steps ride along on .name/extra
                # via the history so the orchestrator can inspect them.
                msg = Message(role="assistant", content=parsed["text"])
                msg.name = "foundry"  # marker; steps available via _last_steps
                self._last_steps = parsed["steps"]
                self._last_model = data.get("model", "")
                return msg
            except Exception as e:  # httpx.HTTPStatusError / transport
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in _RETRYABLE and attempt < 2:
                    last_err = e
                    time.sleep(2 ** attempt)
                    continue
                # 401/400/others propagate immediately
                if status == 401:
                    raise RuntimeError(
                        "Foundry HTTP 401: token invalid/expired — run "
                        "`python3 scripts/foundry_token.py --export` and set FOUNDRY_TOKEN."
                    ) from e
                if status == 400:
                    raise RuntimeError(
                        "Foundry HTTP 400 invalid_payload — payload shape mismatch "
                        "(must be model='model-router', no 'tools' key)."
                    ) from e
                raise
        raise last_err or RuntimeError("foundry request failed")
