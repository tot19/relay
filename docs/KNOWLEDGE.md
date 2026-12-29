# Reuse a verified outcome

This release answers a narrow operator question. Have two accepted incidents supported a reviewed check that is still valid here? When all proofs match, the investigation shows both prior work IDs and the number of percentage points by which **this incident** exceeds its current threshold. The application never learns a new action.

## Try the shared workflow

1. Start [the shared trial](../README.md#run-the-shared-trial). For two distinct routine connection alerts, have Avi submit, Bea approve the synthetic note and Avi accept the outcome. The seeded alert and a new cart alert work. Give each person their own token. Include a review comment if desired. It must never become a guide instruction.
2. As Avi open Value and choose **Propose runbook**. Open Skills and compare both sources. As Bea inspect the draft and choose **Publish guide**. A lead who authors a draft needs a different lead to publish. No guide is available for use while a replacement is pending.
3. Create a new **Cart connections exhausted** signal. Check the current metric and the advisory before approving anything. The guide shows the source revisions and proof. The note still requires a separate decision. Compare the same view as Dev. As Cal the work ID must be unavailable.
4. In this disposable trial, retire the guide as Bea. Refresh the pending alert and check that the guide is gone. Two new source observations are required for a future proposal. Use the [REST contract](API.md) for automated validation.

## Authority and retention

PostgreSQL owns the evidence, memberships, review history and versioned skill catalog under team policies. The exact-match locator is reconstructed per request using an indexed query for at most one approved pointer. The catalog head is independently read and locked, including when a newer draft exists. No model, executable text, generated prompt, embeddings, agent memory service or extra Python dependency is involved. Do not export work history to build a separate source of permission.

| Boundary | Required evidence |
| --- | --- |
| Proposal | Connection saturation anchor in this team. Look at up to 24 recent accepted candidates. Use two distinct eligible closed investigations with an independent approved note and accepted review. Retain source IDs, revision, projection version, evidence hash, actor, role, requester, times and review and note digests. |
| Verification | Reconstruct ticket, change and metric against the pinned fixture. Compare all three bodies and digests, decision and note manifest. Match review event, command response, initiating actor, note mirror and active actor grants. A typed bundle contains fixed steps, policy, verifier and skill versions. Comments and goals never populate it. |
| Promotion | Only an active Atlas lead distinct from the author can publish the current draft. The author and publisher can have participated in source work. A transaction lock serializes changes. Only one concurrent publish wins. A manifest covers identity, metadata and source proof. A separate checksum binds the publisher. These are integrity checks under trusted database administration, not signatures. |
| Read | Require a live scoped reader, exact team, head, version, manifest and approved stage. Reconstruct current source facts and authority under shared locks on every use. Compare the current case revision and version, its evidence and current policy. A pending, matching proposal with metric age at most 15 minutes and change age at most one hour can receive a margin. A missing match returns an empty list. |
| Revocation | A concurrent revocation waits behind an already locked check or is visible to the check. Future reads exclude revoked contributors. An already delivered screen or export cannot be recalled. Never recycle principal IDs. This release assumes trustworthy synchronized clocks and excludes live storage swaps. |
| Retention | Valid from creation to the exclusive expiry, 24 hours after the older source capture. A newer draft immediately displaces the old version. Expiry hides it, without deleting data. A lead can retire the latest version via REST even when hidden, so keep the name and version in the operator record. Retirement clears bundle, author identity, publisher and digests across versions. The tombstone retains team, name, version, dates and retirement actor. Earlier captures cannot be proposed again. |

Retirement is a logical catalog deletion. It does not erase investigation records, audit data, backups or WAL. Operators must manage these separately. No background erasure SLA or general-purpose memory is provided. Revalidate historical note receipts at cold recovery against the separate synthetic target. Online reads use the trusted application mirror. A mismatch between the surviving catalog witness and restored state blocks resumption, including for a lost retirement. Recover a matching cut and a trusted current identity roster under the [operator procedure](RECOVERY.md). Never bypass the witness. A coordinated rollback of every store and trusted external record is outside the design.

## Provider contract and upstream review

Leave `RELAY_MEMORY_PROVIDER` unset or set it to `postgres-exact` in shared mode. Other values fail startup. The [protocol](../shared/provenance.py) accepts `locate(team, key, entries: tuple[Hit, ...]) -> Hit | None`. A Hit is exactly team, skill name, integer version and manifest. The caller reconstructs proof independently. No content, approvals, SQL handles, tokens or tools belong in a locator. A future external implementation needs an isolated, bounded lookup outside the database transaction followed by a fresh authorization and proof check. Keep all failures as misses. Require verified deletion, per-team namespaces and reconstruction from surviving authoritative rows. Do not turn on an untrusted Python plugin.

The inspected project is [Tencent-Hunyuan/Hy-Memory at adee09a8](https://github.com/Tencent-Hunyuan/Hy-Memory/tree/adee09a832e0791b1d1e1631cf8393af2186721a). The [pinned license](https://github.com/Tencent-Hunyuan/Hy-Memory/blob/adee09a832e0791b1d1e1631cf8393af2186721a/LICENSE) matches the Apache-2.0 file in the [2.0.17 wheel](https://pypi.org/project/hy-memory/2.0.17/). Both declare that version. The sampled configuration files differ. See [hashes, observed files and complete wheel dependency declarations](../licenses/memory.json). The project is independent of TencentDB Agent Memory.

The wheel declares Python >=3.9 and dependencies including an OpenAI-compatible client, ChromaDB >=1.5.9, kuzu and tiktoken. The upstream LLM and embedding settings (MEMORY_LLM_* and MEMORY_EMBEDDER_*) and tokenizer assets need an offline, locally mirrored configuration. Source identity, exact transitive and native terms, outbound behavior, tenant isolation and self-hosted model/embedding assets have not been validated together. No runtime integration, model, license clearance or redistribution follows from a top-level license check. Relay ships no Hy-Memory bytes. Its shared profile stays fully local.

To repeat the inspection, put the seven paths under `review_only.files` from the pinned source tree and the separately obtained wheel under one directory, preserving relative paths. No installation is necessary. Run `python -BS quality/memory_profile.py /absolute/review-directory`. Without a directory the gate checks only Relay's profile, upstream pins and absence of those packages in the seven locks.

## Verification and meaning of the measurements

With [verification prerequisites](../quality/SKILL.md) run the following.

```sh
python -m unittest discover -s tests -p test_provenance.py -v
python tests/knowledge_smoke.py
python -BS quality/knowledge_model.py
```

The [pre-change specification](quality/KNOWLEDGE.md) explains the historical control. The live test uses PostgreSQL, Temporal, scoped HTTP, two browser widths, membership lock contention and native restore. The paired experiment uses one incident for both arms, three seeded permutations of six case fixtures and seven adversarial conditions. It randomizes ordering and scores unlabelled outputs before joining arm labels. Cases repeat across seeds. Outputs can reveal whether citations exist. This is deterministic machine grading, without human or model blinding. The off arm skips lookup. Both arms use the same current-evidence decision function. A useful packet requires both exact source IDs and hashes and a correctly recomputed current margin. The experiment checks the evidence digest separately. It cannot establish decision uplift, human time saved or future generalization. Mock tokens approximate one per four serialized characters with normalized timestamps. Mock cost is USD 0.00002 per token. No inference is billed.

The [TLA+ model](../quality/Knowledge.tla) considers one lookup, two versions, six withdrawable predicates, one restore to the first cut and a single disclosure. It requires a live matching reviewed head and no effect at disclosure. A positive restore witness and eleven intentionally broken guard cases check non-vacuity. The model assumes atomic checks, permanent withdrawal within a trace and an independent trusted witness. It does not prove SQL isolation, digest security, liveness or implementation correctness. The service tests exercise the corresponding transaction and rollback boundaries.

## Version 1.2 memory evaluation

See [the 1.2 extension](MEMORY.md) for the additional mandatory episode seal, locked review join, failure on restored knowledge skew and separate diagnostic observations. The earlier evaluation describes structural controls only.
