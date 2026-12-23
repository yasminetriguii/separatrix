#!/usr/bin/env bash
# Provisions the infrastructure and publishes both code bundles.
# Usage: ALERT_EMAIL=you@example.com ./infra/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

GROUP="${GROUP:-rg-separatrix-dev}"
LOCATION="${LOCATION:-northcentralus}"
: "${ALERT_EMAIL:?set ALERT_EMAIL to receive budget alerts}"

PROVIDERS="App Web Storage Insights OperationalInsights ManagedIdentity"
for provider in $PROVIDERS; do az provider register --namespace "Microsoft.$provider"; done
for provider in $PROVIDERS; do az provider register --namespace "Microsoft.$provider" --wait; done

BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
python3 infra/bundle.py workload "$BUILD/workload.zip"
python3 infra/bundle.py analyzer "$BUILD/analyzer.zip"
HASH="$(sha256sum "$BUILD/workload.zip" | cut -d' ' -f1)"

az group create --name "$GROUP" --location "$LOCATION" --tags project=separatrix --output none
DEPLOYER="$(az ad signed-in-user show --query id --output tsv)"

deploy() {
  az deployment group create --resource-group "$GROUP" --name main \
    --template-file infra/main.bicep --output none \
    --parameters workloadHash="$HASH" alertEmail="$ALERT_EMAIL" \
                 deployerObjectId="$DEPLOYER" deployWorkload="$1"
}

output() {
  az deployment group show --resource-group "$GROUP" --name main \
    --query "properties.outputs.$1.value" --output tsv
}

# Containers fetch their code at startup, so the bundle must exist before they do.
echo "Deploying platform"
deploy false

# Role assignments can take a few minutes to reach the storage data plane.
for attempt in $(seq 1 12); do
  if az storage blob upload --account-name "$(output storageName)" --auth-mode login \
       --container-name releases --name "$HASH.zip" --file "$BUILD/workload.zip" \
       --overwrite --output none 2>/dev/null; then
    break
  fi
  [ "$attempt" -lt 12 ] || { echo "bundle upload failed" >&2; exit 1; }
  sleep 15
done

echo "Deploying workload"
deploy true

echo "Publishing analyzer"
az functionapp deployment source config-zip --resource-group "$GROUP" \
  --name "$(output analyzerName)" --src "$BUILD/analyzer.zip" --build-remote true --output none
echo "Analyzer: $(output analyzerUrl)"
