#!/usr/bin/env bash
# Deletes every resource created by deploy.sh.
set -euo pipefail
az group delete --name "${GROUP:-rg-separatrix-dev}"
