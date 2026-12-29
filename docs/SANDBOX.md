# Isolated execution gate

**Status — disabled.** Relay runs the deterministic workflow without evaluating user code. Shared startup rejects any `RELAY_EXECUTION` value except `disabled`. No route, model result, skill, token or actor can launch a shell. The DSH adapter is a trusted optional process. Choose the rules path on hosts where that process is outside policy. The real pinned CLI passed offline policy lint. A labeled test double replaced the gateway in lifecycle tests against real Temporal and PostgreSQL. No container, Kata guest or CNI enforcement was tested.

The [OpenShell v0.1.14 Kubernetes design](https://github.com/ai-openshell/openshell/blob/v0.1.14/docs/kubernetes/setup.mdx) provisions an [Agent Sandbox](https://github.com/kubernetes-sigs/agent-sandbox/tree/v1.0.15) resource, separate supervisor, TLS boundary service and workload. The supervisor initiates the boundary connection. Workload egress stays denied. The supervisor evaluates approved outbound requests on the established channel. A `NetworkPolicy` object alone says nothing about CNI enforcement.

## Operator validation

1. On a dedicated validation host mirror the [OpenShell CLI release](https://github.com/ai-openshell/openshell/releases/tag/v0.1.14) for x86-64 Linux musl. The tarball `openshell-x86_64-unknown-linux-musl.tar.gz` has SHA-256 `227cdf8cc2f02441002e8a4d5a85292acc2ee2dc83446233e6f14f57f64dbfbb`. The probe checks the extracted binary hash and version, uses a clean environment and validates the policy offline by default.

```sh
export OPENSHELL_TELEMETRY_ENABLED=false
python3 -S tests/openshell_probe.py --cli "$HOME/relay-tools/openshell"
```

2. For live testing use a purpose-built disposable environment. Set [gateway and supervisor telemetry off](https://github.com/ai-openshell/openshell/blob/v0.1.14/docs/observability/telemetry.mdx) or rebuild without the telemetry feature. Do not use an existing personal or production gateway. A supported local Docker or Podman gateway requires separate host review, Landlock ABI v3 and safe isolation of its engine privileges from workloads. If a driver needs privileged workloads or other forbidden access, reject it.
3. For Kubernetes, acquire and review the controller [manifest](https://github.com/kubernetes-sigs/agent-sandbox/releases/download/v1.0.15/sandbox.yaml) for v1.0.15, SHA-256 `6a53e333b2215da7e80ae64e540b19186ce4fe077faa49588964b36742aa48ac`. Mirror the OpenShell `openshell` and `openshell-workspace` charts at 0.1.14 from `oci://quay.io/ai-openshell/charts`. Review all transitive images, digest-pin approved local replacements and retain notices. Use the upstream preflight checks for a served Sandbox API. Create the separate test namespaces `openshell` and `relay-probe-atlas` with quotas and workload admission first. Review the rendered resources. The example commands below assume approved local charts, replacement values and a locally mirrored controller manifest. These prerequisites are deliberately site-specific.

```sh
kubectl apply -f "$MIRROR/agent-sandbox-reviewed.yaml"
kubectl apply -f deploy/deny.yaml
helm upgrade --install openshell "$MIRROR/openshell-0.1.14.tgz" --namespace openshell \
  -f deploy/openshell-values.yaml -f "$MIRROR/approved-overrides.yaml"
helm upgrade --install openshell-workspace "$MIRROR/openshell-workspace-0.1.14.tgz" \
  --namespace relay-probe-atlas --set gateway.serviceAccount.name=openshell \
  --set gateway.serviceAccount.namespace=openshell
```

4. Require runtime class `kata-containers` with a compatible guest kernel. Refuse fallback to the default runtime. Inspect actual workload Pods for nonzero UID, no privileged mode, no added capabilities, no privilege escalation, no host namespaces, ports, paths, engine sockets, device mounts, workload service-account token or control-plane secrets. Require seccomp, bounded CPU, memory, storage, processes, wall time, no restarts and a deletion TTL independent of the client. Separate controller permissions from workloads. The overlay is partial, so enforce these invariants at admission. Verify that the chart's immutable bootstrap and supervisor credentials are inaccessible to the workload user. Reject deployments that cannot meet these checks.
5. Prove **both** CNI directions with a reachable synthetic TCP canary and a control Pod. Before starting the gateway verify the test namespace blocks inbound connections from a foreign Pod and outbound connections to the canary, including IPv6 if enabled. After installation inspect the union of all policies. Repeat with the actual workload IP, including a foreign team source. Only the authorized supervisor may initiate the boundary connection. Workload-initiated connections must fail. Restrict the supervisor to the gateway and approved internal targets. Record allowed and denied flows, workload image and policy revisions, identity and Pod specs. If no independent enforcement evidence is available, stop.
6. Provision a short-lived operator identity in a new owner-only OpenShell home with a TLS-verified gateway named `relay-probe` and workspace `relay-probe-atlas`. Disallow inherited providers, auto-approval, broad global policy, external DNS and forwarding. Build `deploy/probe.Containerfile` with a reviewed digest-pinned internal base providing `/usr/bin/python3` and UID 10001, using `deploy` as build context. Mirror only this synthetic image. Use the `.internal` registry naming convention required by the probe. No real artifact belongs in the image.

## Fixed diagnostic adapter

The ordinary application has no execution route. `sandbox.py` runs separately on the trusted, isolated operator host using the local service profile in [setup](ADOPTION.md). Do not distribute DB or OpenShell credentials to participants. The Kubernetes application profile rejects the diagnostic switch. Keep these steps behind the infrastructure gate above.

**Scope.** Start a `pool` incident as an Atlas operator in the rules profile. While its state is `approval`, read the work ID and `result.attempt_id` from REST. Only a different active Atlas lead can request this diagnostic. The handler verifies the bundled case hash, team, ticket and manifest and compares all three persisted snapshots with the fixture. Its immutable JSON input contains the team, work, attempt, revision, fixture ID and evidence, at most 4 KiB. It excludes the goal, model output, secrets, notes, file paths and commands. The gateway receives a fixed program and data on stdin. No model or participant controls the executable.

**Pins.** Install the reviewed OpenShell 0.1.14 CLI and protect its owner-only home. Provision an independently approved effective policy from a trusted staging gateway with the exact image and authored policy. Review `openshell policy get NAME --full --output json` for sandbox scope, `effective` status, sandbox policy source, correct filesystem restrictions and zero network exceptions. Compute the expected digest from the approved object's `policy` member using `relay.contracts.fingerprint`. Never trust a hash derived from the current run as its own approval. Policy changes require review and a new code pin. The adapter follows the pinned [command handlers](https://github.com/ai-openshell/openshell/blob/v0.1.14/crates/openshell-cli/src/run.rs) and [output definitions](https://github.com/ai-openshell/openshell/blob/v0.1.14/crates/openshell-cli/src/output.rs).

```sh
# In the isolated operator environment only, after infrastructure verification
export RELAY_PROBE=openshell-0.1.14
export RELAY_PROBE_IMAGE="$APPROVED_IMAGE"
export RELAY_PROBE_EFFECTIVE_SHA256="$APPROVED_EFFECTIVE_DIGEST"
# Only the diagnostic worker and authorized cleanup operator need these two variables
export RELAY_PROBE_HOME="$PROBE_HOME"
export RELAY_PROBE_CLI="$HOME/relay-tools/openshell"
python sandbox.py worker
```

In a second controlled terminal configure the same database and Temporal parameters and the three non-secret probe pins. The `request` command needs the individual lead credential, without gateway access. Cancellation can also be requested by an active Atlas operator and works with the switch off. Use one command at a time according to the desired test.

```sh
python sandbox.py request "$WORK" "$ATTEMPT" --token-file "$LEAD_FILE"
python tools/client.py --token-file "$LEAD_FILE" "work/$WORK"
python sandbox.py cancel "$WORK" "$ATTEMPT" --token-file "$OPERATOR_FILE"
# After revocation or expiry, with the approved worker configuration
python sandbox.py reconcile "$WORK" "$ATTEMPT" --token-file "$LEAD_FILE"
```

**Lifecycle.** One admission binds `relay/atlas/{work}/probe/{attempt}` to a 120-second grant in PostgreSQL. The workflow uses queue `relay-atlas-probe-v1`. Duplicate dispatch resolves to the original workflow. A worker verifies the grant, actor, attempt, work version, fixture, policy and input repeatedly, including while waiting for an operation. It marks allocation before creation and execution before a single bounded probe. A complete workspace listing must match the generated name, two labels and the observed resource ID. A paginated, foreign, mismatched or ambiguous result stops progress. The worker verifies the effective policy before running the fixed 12-second check. It expects a non-root UID, read-only Atlas input, denied foreign canary, private writable `/sandbox`, no common host mounts or app credentials and failure to reach a reserved documentation address. The latter does not prove CNI enforcement.

**Recovery.** Inspect `probes` on `GET /api/v1/work/{id}` for the stage, input hash, policy hash, proof, cleanup marker, closure actor and audit events. A success needs `passed`, a proof and confirmed removal. `revoked_by` also records the worker closing a completed grant. Lost execution acknowledgement is never replayed. Worker retry can reclaim the exact labeled resource after a lost create response or confirm absence after a lost delete reply. An unconfirmed create without an observed ID remains `reconcile-required`. Look for the exact claim in gateway audit records after TTL and reconcile if it arrives. Never delete a replacement object or delete by wildcard. A crash before dispatch can be retried with identical inputs while authority is fresh. After expiry reconcile the unused grant. Use a new investigation for another diagnostic.

A revoked actor, changed evidence, new work version, cancellation or expiry invalidates the grant. Cleanup retains separate trusted operator authority. Real CLI commands address resources by name. Eliminate competing creators and deleters through exclusive workspace ownership and gateway authorization. There is no atomic gateway compare-and-delete by ID here. An interrupted RPC or killed worker can still leave a running resource. The 120-second idle command, activity heartbeats and database grant cannot guarantee remote termination. Independently enforce short-lived gateway credentials, resource limits, egress denial, deletion TTL, reconciliation and audit. Require an independent live test of these controls.

## Before any broader workload

Keep the Temporal worker, PostgreSQL, identity authority and effect gateway outside the workload. Share accepted artifacts through authorized storage, never a participant's workspace. The probe permits zero network destinations. Approved internal model and MCP calls need a separately reviewed gateway policy and independent target authorization, token audience and scope checks, revocation and per-attempt identity. Validate an allowed read and blocked cross-team read against a real gateway. Kill the worker after provisioning, cancel a running probe, revoke the operator, and inspect workload, gateway, CNI and audit records through restart and TTL. Prove that neither the old nor a replacement process can reuse authority. No real remediation is enabled by this release.
