# Setup & Auth — Azure Agent Blueprint

Verified setup path, including the Foundry Agent Service auth that works
**without** the Azure CLI (the CLI does not install on Termux/Android:
`platform android is not supported` when building `psutil`).

## 1. Local verification (no cloud)
```bash
pip install -r requirements.txt
bash scripts/run_tests.sh          # unit tests, EXIT=0 (hermetic, LocalLLM)
python3 -m src.agent.service 8000  # boots with LocalLLM if no cloud env set
```

## 2. Cloud LLM backends — env selection
`src/agent/service.py build_llm()` picks the backend by env (no secrets in code):

| Precedence | Env set                              | Backend            |
|-----------|--------------------------------------|--------------------|
| 1         | `FOUNDRY_PROJECT_ENDPOINT`           | Foundry Agent Svc  |
| 2         | `AZURE_OPENAI_ENDPOINT`              | Azure OpenAI v1    |
| 3         | (neither)                            | LocalLLM (local)   |

`FOUNDRY_PROJECT_ENDPOINT` accepts either a bare resource URL or a full project
URL. The client extracts the project name from `/api/projects/<project>` and
never doubles that path. Foundry calls use `api-version=v1`.

Endpoints for this project:
```
FOUNDRY_PROJECT_ENDPOINT=https://qmfi-research-project-resource.services.ai.azure.com/api/projects/qmfi-research-project
AZURE_OPENAI_ENDPOINT=https://qmfi-research-project-resource.openai.azure.com/openai/v1
```

A bare Foundry resource URL is also valid:
```
FOUNDRY_PROJECT_ENDPOINT=https://qmfi-research-project-resource.services.ai.azure.com
```

## 3. Foundry auth — Entra token (NOT api-key)
The Foundry quickstart authenticates with `az login` (Entra ID), not an
api-key. The `FoundryClient` therefore supports a **Bearer token**:
- reads `FOUNDRY_TOKEN` from env, OR
- uses `azure-identity` (`DefaultAzureCredential`), OR
- shells out to `az account get-access-token` on a host with `az`, OR
- you pass `token=` at construction.

### 3a. Get a token WITHOUT the Azure CLI (Termux/Android)
`azure-cli` fails to build on Android. Use `azure-identity` (pure Python) +
device-code login instead:

```bash
pip install azure-identity                 # also listed in requirements.txt
python3 scripts/foundry_token.py           # prints the Entra token
# or:
python3 scripts/foundry_token.py --export  # prints FOUNDRY_TOKEN=...
```
The script prints a device code to `$HOME/foundry_code.txt`; open
`https://login.microsoft.com/device`, enter the code, sign in as
`AlexanderKleine@QMFIResearch.onmicrosoft.com` (tenant `885f01ab-…`).
Token scope: `https://ai.azure.com/.default`.

### 3b. Then run with the token
```bash
export FOUNDRY_PROJECT_ENDPOINT="https://qmfi-research-project-resource.services.ai.azure.com/api/projects/qmfi-research-project"
export FOUNDRY_TOKEN="<token from step 3a>"
python3 -m src.agent.service 8000
```

## 4. Azure OpenAI backend (endpoint 1)
Uses the Azure OpenAI v1 API (`OpenAI` client + `/openai/v1/`). Provide a
deployment name from the Azure OpenAI resource
`qmfi-research-project-resource`. Auth is `AZURE_OPENAI_API_KEY` when set;
otherwise Entra / Managed Identity (`DefaultAzureCredential`, scope
`https://cognitiveservices.azure.com/.default`).
```bash
export AZURE_OPENAI_ENDPOINT="https://qmfi-research-project-resource.openai.azure.com/openai/v1"
export AZURE_OPENAI_API_KEY="<key from portal: Keys and Endpoint>"
export AZURE_OPENAI_DEPLOYMENT="gpt-4.1"   # exact deployment name in portal
python3 -m src.agent.service 8000
```
The client also accepts a bare host (`https://<res>.openai.azure.com`) and
normalizes it to `/openai/v1/`.
Note: the api-key `28272…` provided during setup returned HTTP 401
("invalid subscription key") for this resource — confirm the key belongs to
`qmfi-research-project-resource` (Azure OpenAI), not a Foundry project key.

## 5. Deploy (Gold-Path — requires az/azd/docker on a capable host)
```bash
azd up          # or: bash scripts/deploy.sh
```
`scripts/deploy.sh` writes `AZURE_OPENAI_ENDPOINT` (and related vars) into the
azd environment. `infra/main.parameters.json` maps those onto Bicep parameters
such as `openAiEndpoint`. This host (Termux/Android) cannot run `azd up`;
deploy from a Linux/macOS machine or proot-distro Ubuntu with az+azd installed.

## Known issues
- `az` CLI: not installable on Android (psutil build fails).
- `azure-identity` in a venv: its `cryptography` wheel is ABI-incompatible with
  Python 3.14 on Android → install into **system** python (`pip install
  azure-identity`), which ships a compatible `cryptography 49.0.0`.
- `/tmp` is read-only on this host; write transient files to `$HOME`.
- neo MCP: listed as enabled in Hermes but its server module `neo_mcp` is not
  installed → `hermes mcp test neo` fails with "Connection closed". Separate
  from this blueprint; fix by installing the neo server package.
- M365 MCP: built-in app retained (own-Azure-app switch not required per user).
