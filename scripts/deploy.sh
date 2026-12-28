#!/usr/bin/env bash
# scripts/deploy.sh — Reproducible Azure deploy for the Agent Blueprint (Gold-Path).
# Mirrors Azure-Samples convention: azd up one-command, isolated, with cleanup trap.
#
# PREREQUISITES (must exist on the HOST that runs this, NOT the build sandbox):
#   - azure-cli (az), azd, docker  ->  https://learn.microsoft.com/azure/developer/azure-developer-cli/install
#   - Azure subscription + QUOTA for Azure OpenAI (or Foundry) in target region
#
# This script does NOT execute on the Termux build host (no az/azd/docker there);
# it is the artifact you run on an Azure-capable machine. Verified locally for
# syntax only (bash -n).
#
# Env mapping (azd env -> infra/main.parameters.json -> infra/main.bicep):
#   AZURE_LOCATION              -> location
#   AZURE_ENV_NAME              -> environment
#   AZURE_RESOURCE_GROUP        -> resourceGroupName
#   AZURE_OPENAI_ENDPOINT       -> openAiEndpoint
#   AZURE_OPENAI_DEPLOYMENT     -> openAiDeployment
#   FOUNDRY_PROJECT_ENDPOINT    -> foundryProjectEndpoint
#   FOUNDRY_AGENT_ID            -> foundryAgentId
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-${AZURE_RESOURCE_GROUP:-azure-agent-blueprint-dev-rg}}"
LOCATION="${LOCATION:-${AZURE_LOCATION:-eastus}}"
ENV_NAME="${ENV_NAME:-${AZURE_ENV_NAME:-dev}}"
OPENAI_ENDPOINT="${AZURE_OPENAI_ENDPOINT:-}"
OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT:-gpt-4.1}"
FOUNDRY_ENDPOINT="${FOUNDRY_PROJECT_ENDPOINT:-}"
FOUNDRY_AGENT="${FOUNDRY_AGENT_ID:-}"

cleanup() { echo "[deploy] interrupted/cleanup"; }
trap cleanup EXIT

echo "[deploy] using RG=$RESOURCE_GROUP LOCATION=$LOCATION ENV=$ENV_NAME"

# 1) azd auth (interactive on first run; uses current az login otherwise)
azd auth login || { echo "[deploy] azd auth failed"; exit 1; }

# 2) init (idempotent) + provision infra (Bicep)
azd env new "$ENV_NAME" --subscription "$(az account show --query id -o tsv)" || true
azd env set AZURE_LOCATION "$LOCATION"
azd env set AZURE_ENV_NAME "$ENV_NAME"
azd env set AZURE_RESOURCE_GROUP "$RESOURCE_GROUP"
azd env set AZURE_OPENAI_ENDPOINT "$OPENAI_ENDPOINT"
azd env set AZURE_OPENAI_DEPLOYMENT "$OPENAI_DEPLOYMENT"
if [ -n "$FOUNDRY_ENDPOINT" ]; then
  azd env set FOUNDRY_PROJECT_ENDPOINT "$FOUNDRY_ENDPOINT"
fi
if [ -n "$FOUNDRY_AGENT" ]; then
  azd env set FOUNDRY_AGENT_ID "$FOUNDRY_AGENT"
fi
azd provision

# 3) package + deploy container app
azd deploy

echo "[deploy] done. App URL:"
azd env get-values | grep -i containerappurl || true
trap - EXIT
