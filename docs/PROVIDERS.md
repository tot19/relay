# Choosing a model for an investigation

Choose a deployment profile once per isolated site. The original rules engine is offline and needs no weights. The optional `dsh` profile runs the real pinned SDK, binary and FastMCP server against a deterministic Messages responder. The older `local` profile sends one nonstreaming request to a loopback server. All three remain available.

**The new `routed` profile lets a model request evidence and return advice.** It applies to the shared incident investigator alone. Watches, guide lookup, permissions, receipts and the note template remain under local control. An operator selects the destination. A caller can never supply an endpoint, model, credential or tool. Only use disposable synthetic fixtures. Hosted routes transfer those fixtures outside the site and can incur charges.

## Try it without credentials

On a non-root Linux x86-64 test host, set up the [PostgreSQL and Temporal binaries](ADOPTION.md), a fresh CPython 3.12 venv and the reviewed [offline wheels](../quality/SKILL.md). Review the separate [DSH terms](../THIRD_PARTY.md) before using any routed profile. Leave loopback port 30000 free. Remove vendor settings from the test environment.

```sh
python -m pip install --no-index --find-links "$RELAY_WHEELS" --require-hashes \
  -r requirements-shared.lock -r requirements-mcp.lock -r requirements-dsh.lock \
  -r requirements-bedrock.lock
python -m pip check
python tests/provider_smoke.py
```

This starts disposable databases, Temporal, API and worker processes. See three complete investigations through an authenticated MCP submission, CLI signal and REST submission. The two hosted cases intercept serialized HTTP calls inside a **test-only child**, after auth and signing, with fake credentials and a network guard. The normal worker connects to a real loopback HTTP test server for the compatible case. Verify three DSH/FastMCP receipts per successful case, team isolation, failure fences and zero approvals or notes. The cloud tests measure protocol behavior. No model, vendor availability, pricing or GPU performance is tested.

## Configure a private evaluation

Use a **new** native shared site from [the deployment guide](ADOPTION.md). The Helm profile and core image deliberately support rules only. For a native worker install the locks above, omitting the Bedrock lock if there is no AWS route. Each API and worker needs the same reviewed nonsecret policy bytes, digest and profile. Only workers get provider credentials. Do not use the tests as a service entry point.

1. Place a JSON array in a regular file in a trusted directory. Use an absolute path, no symlink, at most 4096 bytes, mode 0600 or 0644. Use one row per enabled team. An omitted team cannot open or retry a routed investigation. The fixed agent is `incident-investigator`. Each row pins a single allowed model ID. Choose a stable ID and independently verify its license and tool capabilities.
2. For a self-hosted endpoint, run a reviewed server in the same trusted network namespace. Bind only to 127.0.0.1. A local example for a model served under the alias `relay-tools` follows.

```json
[{"team":"atlas","agent":"incident-investigator","provider":"compatible","model":"relay-tools","port":8000,"timeout":10,"retries":0}]
```

3. In both trusted service environments, after reviewing the file, pin its digest through the deployment system. Never auto-approve changed bytes on restart.

```sh
sha256sum /private/relay/routes.json
export RELAY_PROVIDER=routed RELAY_TOOLS=mcp RELAY_MCP=enabled
export RELAY_ROUTE_FILE=/private/relay/routes.json
export RELAY_ROUTE_SHA256='<independently reviewed lowercase hex digest>'
```

4. Leave `RELAY_MODEL` and `RELAY_MODEL_URL` unset. Start `python multi.py worker` and `python multi.py serve` separately. Follow the [signal and evidence example](API.md). Read `result.inference` using the returned work ID or MCP `get_investigation`. A valid proposal still needs a separately authorized approval. To rotate a route, pause ingress and drain outstanding work before replacing the file and pinned digest on all processes. Keep old deployments isolated.

### Optional hosted profiles

Enabling any cloud row additionally requires `RELAY_CLOUD_APPROVAL` equal to the reviewed file digest on every process. This is a second explicit configuration check. Protect both settings, file ownership and service identities outside Relay. The digest cannot authenticate an operator who controls the deployment. Keep this value unset for offline operation. The following example illustrates structure only. Model access, region, request shape, commercial terms and data retention must be verified independently before any live exercise.

```json
[
  {"team":"atlas","agent":"incident-investigator","provider":"openai","model":"gpt-4.1-mini","timeout":10,"retries":1},
  {"team":"harbor","agent":"incident-investigator","provider":"bedrock","model":"amazon.nova-pro-v1:0","region":"us-east-1","timeout":10,"retries":0}
]
```

| Route | Wire contract | Operator boundary |
| --- | --- | --- |
| OpenAI | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) over HTTPS to api.openai.com only. Streaming SSE, [function calls](https://developers.openai.com/api/docs/guides/function-calling), include_usage, store false, maximum 1024 completion tokens per round | Worker-only `RELAY_OPENAI_KEY_DIR` points to a private absolute directory. Provide one regular file named atlas.openai or harbor.openai for each enabled team, mode 0600, no symlinks, containing a dedicated restricted project key. No global API key lookup, alternate base, environment proxy or redirect. Store false does not guarantee zero vendor retention. |
| AWS | [ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html) through Botocore, SigV4 to the fixed regional Bedrock Runtime host. ToolChoice any for the first turn. Maximum 1024 tokens per round. Model ID only, no ARN | One AWS team per site and one restricted IAM role. Allow bedrock:InvokeModelWithResponseStream only for approved resources. Verify routing and geographic scope independently, including cross-region inference profiles. Region allowlist in [routing.py](../relay/routing.py). No custom service URL. |
| Compatible | Streaming Chat Completions with max_tokens, required tool selection and usage frames. HTTP to 127.0.0.1 on 8000, 30000 or 11434 only. No auth header | Only on an isolated host with a trusted listener. Configure [vLLM](https://docs.vllm.ai/en/stable/serving/openai_compatible_server/) or [SGLang](https://docs.sglang.ai/basic_usage/openai_api_completions.html) with the appropriate tool parser, template, model alias and support for three calls. GPU hardware including B300 is independent of the protocol. A compatible server name alone does not establish support. |

The [AWS credential chain](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html) runs under a fresh private HOME. The worker child allows standard AWS access ID, secret and session token variables, role ARN and web identity token file with optional role session name, the relative ECS credentials URI, and the EC2 metadata disable flag. Prefer short-lived workload credentials. Set `AWS_EC2_METADATA_DISABLED=true` when instance metadata is unnecessary. Allow only required regional STS, metadata and service endpoints. No inherited user profiles, credential commands, custom full URI, endpoint settings or arbitrary proxy. Credentials are resolved by the SDK inside each bounded attempt. Only synthetic environment credentials and local signing were exercised.

## Data and execution contract

1. Authorization and the selected policy digest bind to the durable team and event ID. A PostgreSQL compare-and-set on `requests.model_attempt` reserves one logical attempt. An activity with an uncertain outcome cannot silently resend it. The worker rechecks the work version, pending cancellation or newer evidence, live authority and policy before sending, while waiting and at each tool read. These checks cannot recall an already dispatched request.
2. The first turn contains a fixed instruction, synthetic work ID and three exact read schemas. The vendor sees no free-form user goal, history, guide, grant or staff token. An entire turn must finish with tool_calls or tool_use. Reject additional prose, other tools, duplicate IDs, wrong work, incomplete arguments or missing termination. No partially streamed operation runs.
3. The pinned SDK consumes those validated calls in canonical order via the local Messages bridge. A short-lived capability gates a separate FastMCP server. Match all tool IDs and the actual ticket, metric and change against the expected snapshot. The bridge is a constrained protocol translator. It does not pass cloud credentials to DSH.
4. Send only that plan, fixed instruction and those evidence records for a second model turn. Require stop or end_turn, JSON containing decision, reason and refs, no additional tools or reasoning blocks and complete SSE termination where applicable. Some real models will fail this deliberately strict contract. Validate citations and policy through [safe_advice](../relay/policy.py). Only a fixed local note can be proposed. Displayed advice is untrusted text. This is no guarantee of factual correctness.

Each row sets a 2–10 second wall budget per send and zero or one additional try per turn after a pre-stream 429 only (also require ThrottlingException on AWS). The retry delay is 400 ms. No SDK inference retries, implicit failover or repeat on auth, malformed output, disconnect, ambiguous completion or deadline. The aggregate investigator budget is 32 seconds inside a 40-second activity. The DSH subprocess deadline is 11 seconds. In-flight requests are polled at approximately 300 ms intervals plus database time. A parent crash can leave a request executing remotely or a child until timeout. A worker or model host is a trusted boundary, with OS-level resource and egress controls required.

A withdrawal can surface as failed work. Refresh the version and explicitly cancel again if needed. After an uncertain send investigate usage first. A deliberate retry requires a fresh current command and may incur charges. The lab cannot guarantee exactly-once vendor billing or reconcile a forgotten request after a full site rollback. Keep hosted egress closed during recovery.

## Reading results

A successful work result reports `provider: routed`, the session, attempt and three receipts. Its inference object includes provider, configured model, optional region, policy hash, agent, retries and usage. The configured ID is the requested model, with no attestation of resolved weights. Per-turn `provider_input_tokens` preserves raw input. Normalized input includes cached tokens, using the OpenAI cached subset and the additive [Bedrock usage](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_TokenUsage.html) [cache accounting](https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-token-burndown.html). Invalid totals fail. Missing usage or cache details propagate null for affected sums. Price is always unknown (`cost_usd: null`). The team ledger's mock_tokens and mock_usd are separate synthetic estimates. Failed attempts can consume tokens without a report. Only bounded failure codes enter history, never raw SDK errors.

## Why two transport clients

The audited [DSH 0.3.0rc2 SDK](https://pypi.org/project/deepseek-harness-sdk/0.3.0rc2/) exposes model/profile choices and maps its URL and key conveniences to DeepSeek settings. The [upstream pi-ai documentation](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/llm/llm-pi-ai/README.md) describes catalog routing including OpenAI and Bedrock. The runtime notices mention pi-ai. Neither proves the exact minimal binary's routing, credential scope or retry behavior. Relay keeps DSH's actual session and tool machinery, uses existing HTTPX for Chat Completions and adds only the optional Botocore lock for AWS. It makes no assertion of native vendor execution inside the binary. See the [preregistered checks](quality/PROVIDER-PLAN.md), [worker boundary](../shared/inference.py), [wire transports](../relay/model_wire.py) and [validated streams](../relay/streams.py).
