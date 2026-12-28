# Azure Agent Blueprint — Production-Grade Multi-Agent Workflow

A reproducible, cloud-ready agent scaffold built from the Microsoft **Gold-Path**
observed across 13 repos in `Microsoft/`:
`agent-framework` · `durable-task-extension` · `mcp` · `azure-finops-agent` ·
`foundry-agent-webapp` · `get-started-with-ai-agents` · `serverless-chat-langchainjs-purview`.

## What this is
- **Dependency-free agent core** (`src/agent/base.py`) — Agent + Tool + LLMClient
  abstractions implementing MAF-style **orchestration chaining** with a bounded
  step count (no infinite tool loops).
- **MCP-compatible tools** (`src/tools/builtin.py`) — cost lookup, remediation
  script generation (**write, never delete** guardrail, per azure-finops-agent).
- **Orchestrator** (`src/orchestrator/chain.py`) — sequential multi-agent pipeline
  with pluggable checkpointing (durable-task `reliable_streaming` pattern).
- **Observability** (`src/agent/observability.py`) — OpenTelemetry + Azure Monitor
  (Application Insights), on by default (matches get-started / foundry samples).
- **Two cloud LLM backends, env-selected** (no secrets in code):
  - `src/agent/azure.py` — Azure OpenAI v1 (`OpenAI` client, `/openai/v1/`)
  - `src/agent/foundry.py` — **Azure AI Foundry Agent Service** (endpoint 2,
    project URL, `api-version=v1`). Selected when `FOUNDRY_PROJECT_ENDPOINT` is set.
- **Infra-as-Code** (`infra/main.bicep` + `azure.yaml`) — `azd up` one-command
  deploy: RG → Log Analytics + App Insights → Container App + Managed Identity.
- **Container** (`Dockerfile`, non-root) + **HTTP service** (`src/agent/service.py`).

## Architecture
```
User → Container App (svc, :8000) → Managed Identity
     → Agent loop → Tools (MCP-style) | Azure OpenAI / Foundry
     → OpenTelemetry → Application Insights
     (IaC: Bicep provisioned via azd)
```

## Local verification (no Azure needed)
```bash
python -m pip install -r requirements.txt
python -m pytest tests/ -q
bash scripts/run_tests.sh
python -m src.agent.service 8000     # smoke-test HTTP endpoint
bash -n scripts/deploy.sh            # syntax-check deploy script
```
Uses `LocalLLM` so the full agent loop + tool dispatch run hermetically.

## Deploy (Gold-Path — run on an Azure-capable host)
Prereqs: `az`, `azd`, `docker` installed; Azure subscription with Azure OpenAI
or Foundry quota in the target region.

Two LLM backends are supported (selected by env, no secrets in code):
- **Azure AI Foundry Agent Service** (endpoint 2): set `FOUNDRY_PROJECT_ENDPOINT`
  to a bare resource URL or a full project URL, e.g.
  `https://<account>.services.ai.azure.com`
  or
  `https://<account>.services.ai.azure.com/api/projects/<project>`
  and optionally `FOUNDRY_AGENT_ID` + `FOUNDRY_API_KEY` (or Entra token).
  The client calls the responses protocol with `api-version=v1`.
- **Azure OpenAI** (endpoint 1): set `AZURE_OPENAI_ENDPOINT` (bare host or
  `/openai/v1`) and optionally `AZURE_OPENAI_API_KEY`. When the key is unset,
  the client uses Entra / Managed Identity (`DefaultAzureCredential`).
  `AZURE_OPENAI_DEPLOYMENT` defaults to `gpt-4.1`.
If neither is set, the service falls back to `LocalLLM` (hermetic local runs).
```bash
export AZURE_OPENAI_ENDPOINT="https://<your>.openai.azure.com/"
export AZURE_OPENAI_DEPLOYMENT="gpt-4.1"
bash scripts/deploy.sh
```
`azd up` provisions infra/bicep, builds the container, and deploys to Container Apps.
`scripts/deploy.sh` sets `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_DEPLOYMENT`, which
`infra/main.parameters.json` maps onto the Bicep parameters `openAiEndpoint` /
`openAiDeployment`. Swap `LocalLLM` → `AzureOpenAIClient` by setting
`AZURE_OPENAI_ENDPOINT` (Bicep injects it into the Container App env).

## Guardrails (inherited from the samples)
- Tools are **read/write, never delete**.
- Step budget bounds the agent loop.
- Tool errors are caught, never crash the loop.
- Least-privilege: non-root container + user-assigned Managed Identity (no secrets).

## Status
Verified locally: unit tests pass, service boots, deploy script syntax-checks.
**Not** deployed here — the Termux build host has no `az`/`azd`/`docker`.
Run `scripts/deploy.sh` on an Azure-enabled machine to stand up the live system.
