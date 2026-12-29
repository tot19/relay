#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")/.."
: "${RELAY_SCHEMAS:?Set the local Kubernetes 1.33.0 standalone-strict schema directory}"
checks="$PWD/ci/schemas.sha256"
(cd "$RELAY_SCHEMAS" && sha256sum -c "$checks")
tmp=$(mktemp -d)
trap 'rm -f "$tmp/core.yaml" "$tmp/extended.yaml"; rmdir "$tmp"' EXIT
set -- --set-string image.repository=registry.example.internal/relay --set-string image.digest=sha256:1111111111111111111111111111111111111111111111111111111111111111
if helm template relay deploy/relay > /dev/null 2>&1; then
  echo "Refusing an unpinned image is required" >&2
  exit 1
fi
helm lint --strict deploy/relay "$@"
render() {
  file=$1
  shift
  helm template relay deploy/relay -n relay --kube-version 1.33.0 "$@" > "$file"
  kubeconform -strict -summary -kubernetes-version 1.33.0 -schema-location "$RELAY_SCHEMAS/{{.ResourceKind}}{{.KindSuffix}}.json" "$file"
  grep -q '/admission-ready' "$file"
  test "$(grep -c 'kind: Deployment$' "$file")" = 2
  test "$(grep -c 'kind: NetworkPolicy$' "$file")" = 3
  test "$(grep -c 'readOnlyRootFilesystem: true' "$file")" -ge 2
  if grep -Eq '(kind: (Secret|Ingress|ClusterRole)|hostPath:|privileged: true|type: (LoadBalancer|NodePort))' "$file"; then exit 1; fi
}
render "$tmp/core.yaml" "$@"
render "$tmp/extended.yaml" "$@" --set api.mcp=true,api.oidc.enabled=true,api.oidc.issuer=https://id.internal,api.oidc.audience=relay,init.enabled=false,worker.replicas=4
grep -q 'value: "enabled"' "$tmp/extended.yaml"
grep -q 'replicas: 4' "$tmp/extended.yaml"
grep -q 'kind: Job' "$tmp/core.yaml"
grep -q 'relay-1.2.0-eval' "$tmp/core.yaml"
grep -q 'relay-init-temporal' "$tmp/core.yaml"
test "$(grep -c RELAY_TEMPORAL_HOST "$tmp/core.yaml")" = 3
if grep -q 'relay-init-temporal' "$tmp/extended.yaml"; then exit 1; fi
