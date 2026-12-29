# Provider acceptance · frozen before implementation

The 1.0.0-eval ZIP SHA-256 is c6962c735b366948e00a037286e32b9f67fea6eef42733a2d793ef7f7d0834ae. Its shared configuration rejects the new routed profile. Its real DSH adapter uses a fixture responder. The older single-response local transport cannot parse streamed tool calls.

| Invariant | Required observation |
| --- | --- |
| An untrusted caller cannot change providers, models, tools or credentials | Reject extra fields before admission. Deny a missing team and any agent except the incident investigator. Refuse mismatched policy digests, ignored cloud intent, endpoint overrides and cross-work calls. Test with actual REST and MCP. |
| One logical plan can authorize three reads only | Require complete, unique ticket, metric and change calls for exactly the admitted work. Validate split arguments, early ends, tool IDs, content blocks and malicious fields. Bind all three DSH and FastMCP receipts before the second vendor round. Reject additional tools. |
| No credential or vendor error content in public results | Use generated local test keys. Exercise SigV4 signing and chat authorization against doubles. Require no redirects, proxy inheritance, credential delivery to DSH or response body in failures. Verify agent status and evidence separately. |
| Bounded work with no implicit replay after ambiguous sends | One durable attempt per authorized event, one transport send per round except one explicitly acknowledged throttle when configured. Inject lost responses, timeout, cancellation, worker restart and concurrent redelivery. Check changed authority before sending evidence. |
| No inflated value claims | Keep missing usage and prices unknown. Test fragmented streams and cached token counts, malformed totals, booleans, discounts and missing fields. Keep modeled ledger separate. |
| Preserve the evaluation | Compare 32 prior floors, maintain architecture fingerprints, controls, replay, load, recovery and release gates. Require a bounded verifier with deliberately broken variants and actual-code properties. Run a fresh offline installation from the exact source. |

All input is synthetic. No vendor call is authorized. A supported transport is distinct from live compatibility of a particular model or cluster.
