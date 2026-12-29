# Kubernetes deployment

Kubernetes is the primary deployment target. The [Relay chart](../deploy/relay/) owns the private API service, independent API and worker Deployments, restricted service accounts, three additive network policies and an optional schema Job. Use a dedicated namespace and a new database and Temporal namespace per installation. [The native trial and Compose](ADOPTION.md) are local evaluation options.

The local OCI builder, pinned base, Helm render and strict Kubernetes schema checks were exercised. Cluster admission, mTLS handshakes with the managed services, CNI enforcement, pod eviction, volume modes on a kubelet, ingress and disaster recovery require live verification. The reference supports only synthetic rules in cluster mode. No hosted registration, external inference, telemetry destination, registry push or cloud control plane is required.

## 1. Mirror inputs

Use a clean CPython 3.12 glibc Linux amd64 build host. On an approved acquisition host mirror the exact wheels, tool releases and base manifest. Review [the third-party inventory](../THIRD_PARTY.md). Keep all mirrors and outputs outside the source tree. The following acquisition example uses an empty local mirror directory.

```sh
export MIRROR="$HOME/relay-mirror"
mkdir -p "$MIRROR/wheels" "$MIRROR/schemas"
python3 -m pip download -d "$MIRROR/wheels" -r requirements-shared.lock
base=sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7
crane pull --platform linux/amd64 --format=oci "docker.io/library/python@$base" "$MIRROR/base"
rev=d1c4696e4196b30341bd6831f1eaead0585ce936
for schema in deployment-apps-v1 job-batch-v1 service-v1 serviceaccount-v1 networkpolicy-networking-v1; do
  curl -fsSL "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/$rev/v1.33.0-standalone-strict/$schema.json" -o "$MIRROR/schemas/$schema.json"
done
```

For the optional JWT build add `-r requirements-oidc.lock` to the wheel download. For the MCP build add `-r requirements-mcp.lock`. This last lock also supplies the JWT packages and contains MPL-2.0 certifi. The MCP profile requires a separate licensing decision. No DSH binary, model, OpenShell control identity or test browser belongs in an application image.

## 2. Build and validate offline

Use GNU tar, umoci 0.6.0, Helm 3.19.0 and kubeconform 0.7.0 on PATH. Input and output directories must be private and trusted. Set `MIRROR` to the transferred absolute directory. Use a fresh output path. Run from the verified source extraction.

```sh
sha256sum -c SHA256SUMS
export RELAY_WHEELS="$MIRROR/wheels" RELAY_BASE_OCI="$MIRROR/base"
export RELAY_SCHEMAS="$MIRROR/schemas" RELAY_OUTPUT="$MIRROR/relay-1.2.0-eval-core"
sh ci/profile.sh
sh ci/chart.sh
PROFILE=core sh ci/oci.sh
SYFT_CHECK_FOR_APP_UPDATE=false syft scan "oci-dir:$RELAY_OUTPUT" -o spdx-json="$MIRROR/relay-core.spdx.json" -o syft-json="$MIRROR/relay-core.syft.json"
python3 -S tools/check_profile.py --image-scan "$MIRROR/relay-core.syft.json"
```

`ci/oci.sh` copies the verified base by digest, installs hashed wheels into a staging tree, checks local imports, adds an application layer, sets UID and GID 10001 and checks every referenced blob and the final image configuration. The local layout tag is `relay`. Generated console scripts are excluded, along with their path-dependent orphaned RECORD entries in the staging directory. The original signed or hashed input wheels stay untouched. The full gate builds the core layout again under a different venv path and requires the two OCI manifest digests to match. To repeat on a verified core output use `python3 -BS quality/rebuild_image.py "$RELAY_OUTPUT"` with the same approved mirrors and build tools. This check covers one matched CPython and pip toolchain on one host. Change `PROFILE` to `oidc` or `mcp` and choose another output directory for that variant. Save the printed manifest digest with the SBOM. Perform an independent scan and sign your artifact before importing the layout into your own private registry. Record the served digest again if a registry transforms manifests. No script pushes anything. The alternate [BuildKit recipe](../deploy/Containerfile) uses `wheelhouse/` in the context and `--build-arg PYTHON_BASE=...@sha256:...` for a local mirror. It was not built here. Its venv layer differs from the OCI layout, so scan and validate it separately.

## 3. Supply infrastructure

- Provision a self-hosted [Temporal OSS cluster](https://github.com/temporalio/helm-charts) with the upstream chart and operator-managed persistence and migrations. Create workflow namespace `relay` and allow the API identity to start and update workflows, the worker identity to poll and complete work and both identities to signal watch IDs and check health. Require mTLS, server-side authorization and no external version checks. Workers poll `relay-12-eval` with build relay-1.2.0-eval. Grant both services read access to the site marker history. The separate init identity must start, signal and read the deployment marker. Keep the test CLI development server and Compose auto-setup out of the cluster.
- Use separately managed [PostgreSQL](https://www.postgresql.org/) with TLS, dedicated databases `relay` and `relay_target` on the same server and a non-superuser login `relay` without BYPASSRLS with schema ownership for initialization. Each process uses up to eight application connections plus a short target connection per concurrent approval or health check. Plan capacity for rolling upgrades and readiness checks. Scope remains application-enforced. The example shares an application login between API and worker. Define distinct least-privilege DB grants and protect direct DB access before sensitive deployments.
- Set names, ports and TLS SANs to match the chart. Defaults use `postgres.data.svc.cluster.local:5432`, `temporal-frontend.temporal.svc.cluster.local:7233` and `relay-api.relay.svc.cluster.local:8765` for release `relay` in namespace `relay`. Use server certificates for the exact service names. For HTTPS supply an appropriate client trust root. Optional private proxy DNS needs a matching SAN and `api.authority`. Only private in-cluster services are accepted for the database and Temporal.
- Provision the following existing Secrets using your self-hosted secret controller. Choose `secrets.*` names via a site values file. No secret values belong in Git, Helm arguments, environment variables or logs.

| Default Secret | Exact keys | Mounted by |
| --- | --- | --- |
| `relay-db` | `db-pass` with at least 24 random characters, `postgres-ca.crt` | API, worker, schema Job |
| `relay-api-temporal`, `relay-worker-temporal`, `relay-init-temporal` | `ca.crt`, `tls.crt`, `tls.key` | Respective workload only |
| `relay-https` | `tls.crt`, `tls.key` | API only |
| `relay-jwks` | `jwks.json` with the issuer's approved public keys | JWT-enabled API only |

Secrets project read-only under `/run/relay` with mode 0440. Use restrictive workload and operator RBAC, encrypted secret storage and controlled rotation with overlap and restart. The API and worker receive no Kubernetes API token. Supply image pull access at the node or through site-managed service account policy. Pod filesystems are read-only except bounded memory-backed `/tmp`. The worker updates a liveness timestamp from its event loop. Its readiness checks query PostgreSQL and Temporal. HTTPS startup and liveness probes call `/health` with an explicit Host. The API readiness probe calls `/admission-ready` so an engine outage leaves scoped reads and bounded intake reachable. It can succeed while intake is saturated or a write would fail. Separately monitor `/ready` for combined database and Temporal service health, verify gRPC health access and alert on old admissions. The client connects lazily, so a healthy startup cannot establish Temporal credentials. Probe success cannot validate client trust or the complete workflow.

## 4. Install privately and verify

Set `REPOSITORY` to your private mirror repository without tag or digest, `DIGEST` to the verified immutable reference beginning with `sha256:` and `SITE` to a reviewed values file. The chart refuses an absent digest. The all-ones digest in the render test is purely a placeholder. Override the four network peers to match real pod labels, namespace names and DNS. The example assumes CoreDNS pods, direct service ports and a CNI enforcing both directions. Test NodeLocal DNS, service address translation and mesh sidecars explicitly if present.

```sh
helm template relay deploy/relay -n relay -f "$SITE" \
  --set-string image.repository="$REPOSITORY" --set-string image.digest="$DIGEST" > "$MIRROR/site.yaml"
kubeconform -strict -summary -kubernetes-version 1.33.0 \
  -schema-location "$RELAY_SCHEMAS/{{.ResourceKind}}{{.KindSuffix}}.json" "$MIRROR/site.yaml"
helm upgrade --install relay deploy/relay -n relay -f "$SITE" \
  --set-string image.repository="$REPOSITORY" --set-string image.digest="$DIGEST" \
  --wait --wait-for-jobs --timeout 10m
```

Prepare a restricted namespace and default deny policies before installation. The Job runs `python multi.py init` for a fresh schema. On an initialized site it checks the three stores. Follow the [recovery guide](RECOVERY.md). Disable `init.enabled` after site-controlled preparation. Never direct a new release at an unreviewed existing database. A readiness check holds API traffic while dependencies come up. Keep clients disconnected until schema and access policies have been verified.

Use a tightly controlled, temporary admin Job based on the schema Job's security context and DB-only mount to run `python multi.py member atlas operator avi --subject subject-01` and provision a separate lead. Configure `api.oidc.enabled=true`, exact `api.oidc.issuer` and `api.oidc.audience` in the site file with the appropriate image. The API verifies offline RS256 JWTs. No browser SSO flow is implemented. For a local-token evaluation use `--out /private/avi` instead, with a dedicated private writable delivery volume, one distinct credential per actor and no credentials in logs. Never give participants pod exec or shared admin access. Use the same admin procedure for `python multi.py revoke avi`. See [identity setup](ADOPTION.md).

Only a ClusterIP is created. The optional site-managed authenticated proxy must use HTTPS to the API, verify its SAN, preserve the approved Host and Origin, avoid body or credential logging, pass one individual bearer, and set a timeout greater than 80 seconds. No forwarding headers grant access. Protect the client namespace and admission of its allowed pod labels. Validate positive and negative traffic with independent canaries and flow logs. Check DNS, PostgreSQL and Temporal access by workload, blocked external egress, rejected foreign clients, a denied missing bearer and TLS hostname failure. Repeat the multi-client workflow, kill and restart one worker, roll API replicas, verify one note and test backup restoration. Set `api.replicas` and `worker.replicas` independently. NetworkPolicy is additive. Other policies and host access can invalidate these expectations. [OpenShell](SANDBOX.md) has an independent deployment and test gate.

## Local observability

`api.traceLog` enables JSON request records on stdout for REST. Valid W3C `traceparent` supplies the trace ID, otherwise Relay creates a random ID. Correlate `trace_id`, `span_id`, `request_id`, `operation`, `http.response.status_code`, `duration_ms` and optional `work_id`. Use `X-Request-ID` for support. Reconciliation records include team, work, command digest prefix, epoch, database `age_ms` at claim and outcome. Never use digest or work ID as unbounded metric labels. Treat caller-supplied trace IDs as untrusted. A self-hosted OpenTelemetry Collector can parse these JSON logs and derive request counters and latency histograms by operation and status. Exclude work, actor and request IDs from metric labels. Use `python multi.py export atlas` for work, attempt, provider and elapsed time and correlate with the Temporal workflow ID. Retain data privately. This release has no native OTLP exporter, cross-service span propagation, MCP request tracing or external telemetry callback.

## Replica recovery exercise

Every API runs its own bounded PostgreSQL delivery lanes. Keep at least one API replica available to repair in-flight submissions. Account for six pollers per API, up to eight pooled connections per API or worker and service overhead. Use a new pair of databases and Temporal namespace for 1.2.0-eval. Pending v0.4 requests have no recoverable command body. Do not mix versions. Repeat the [process-level acceptance matrix](quality/DELIVERY.md) with real pod deletion, API and worker disruptions, leader changes, clock shifts, ingress retries and storage restore before choosing alert or capacity thresholds. The process fixture tests local process failure only.
