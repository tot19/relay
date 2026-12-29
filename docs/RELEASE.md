# Relay 1.2.0-eval · Release decision

**Scope approved for isolated synthetic adopter evaluation only.** Stop feature work here. There is no production or general-availability designation. No prior deployment is upgraded. Use a fresh PostgreSQL pair, new Temporal namespace, protocol 12 and queue `relay-12-eval`. See [recovery and rollback](RECOVERY.md).

## Longitudinal memory decision

This is a reproducible **evaluation** of a new read path and a controlled diagnostic task. Review [the protocol](quality/LONGITUDINAL.md), [risk and source interpretation](MEMORY.md), [the exact AST delta](quality/delta-12.json) and [reproduction commands](BENCHMARK.md) with the separate quality archive. The working hypothesis requires a positive recurring-task effect and noninferiority under controls and shock. Report a failed hypothesis even when correctness gates pass. No third-party memory engine, autonomous learning or production performance decision is included. Keep the optional reader out of application images. Require independently verified licenses, tenant-safe storage, longer-horizon operations, a second approved model and actual cost data before broader adoption.

## Provider history from the preceding milestone

Keep the offline profile as the default. [The planned controls](quality/PROVIDER-PLAN.md) target a gap reproduced with the unmodified 1.0 release. Its shared config rejected routed inference. An initial signed Botocore test exposed a client without context-manager support. The transport now closes it explicitly. A successful round trip against local fixtures only establishes compatibility with the tested subset of the protocol. Require an independent, approved synthetic pilot against each proposed model before enabling a provider. Review supported tool and usage frames, capacity limits, commercial and regional terms, isolation, redaction, billing and cancellation.

A held 1.1 candidate caught an optional test loading HTTPX in the core-only environment. The string 0 was truthy. Test profile selectors now require an explicit 1. Recheck the lean environment separately and require every opt-in case in the full gate. No runtime or dependency selection changed.

The next candidate stopped during restore. The historical poller tried to verify the old workflow digest against the new retry logic. The test now imports exact frozen workflow and scope bytes from the prior release and verifies both hashes and module paths. Its original workflow digest, legacy queue and lack of activities remain intact. This fixture is test-only.

## Evidence to require

- Verify the exact source digest, SHA256SUMS and protected policy digest against the separate evidence, then repeat the [release procedure](../quality/SKILL.md). Check the prior-release denial, signed synthetic requests, live lab outcomes and the [model and negative controls](../quality/Inference.tla). A lifecycle trace through real Temporal is distinct from live model behavior.
- Keep all previous decision and guide controls. The [operator demo](OPERATOR.md) should still work independently of provider configuration. Prior held candidates and corrections remain in their respective release evidence.
- The [AST review](quality/delta-11.json) and protected floors preserve the earlier ratchets. Behavioral, mutation, timed load, replay, cold restore, Helm schema, OCI rebuild, application license and secret gates remain mandatory. All failures must remain visible. Single-host load data describes the fixed workload and hardware only.
- The source is Apache-2.0. The [profile](../licenses/application.json) covers the pinned core Python distributions. Follow the [component inventory](../THIRD_PARTY.md) through native bridges, optional DSH binary and plugins, OS, separate services, browser and build tooling. MPL, other copyleft, custom and unresolved entries remain separate review decisions. The OCI inventory in the evidence is for the measured core image only. No weights or third-party binaries ship in this source. Obtain clearance for the exact builds and runtime before use.

## Adoption gates in order

1. **Choose the pilot boundary.** Decide whether to authorize one owner-operated, internal, read-only signal source in an isolated shadow evaluation. First repeat the synthetic script on adopter infrastructure. Require named data and security owners, agreed labels for real decisions and clears, predeclared missed and false interruption budgets, retention and rollback. Keep the pilot disabled until approved. No live incident connectors or outbound notifications ship here.
2. **Prove the deployment.** Use supported PostgreSQL and Temporal installations. Exercise Kubernetes ingress, TLS, service identity, ingress and egress enforcement, audit, revocation under real SSO and key rotation, least privilege, disaster recovery, upgrade, capacity and overload objectives. Execute the offline mirror and disconnected runtime test. Rendering and loopback execution cannot certify these controls.
3. **Review each new trust boundary separately.** Live OpenShell, secure runtime such as Kata, CNI, agentgateway and any optional Hy-Memory deployment need their own containment, receipt, licensing and provenance evidence. Keep arbitrary execution off. No production changes, privileged agent actions or real business value claims are authorized.
4. **Defer interface expansion.** Physical phone continuity, Slack, AG-UI and any management product require a demonstrated adopter need, privacy review and their own scoped identity and replay tests. The existing team summary uses only synthetic aggregate categories.

Production consideration requires all relevant gates, independent security and licensing review, monitored service objectives, tested incident response and an explicit deployment decision by the adopter.

## Resource regression found before release

An earlier 1.2 candidate (source SHA-256 5f37f5cfe218edc65709cbe9ca6415c65f1cdd9d3236017d6fcdd19812a093b3) passed the inherited suite but failed the separate paired RSS comparison. The median B/A ratio was 1.252 at a frozen 1.15 ceiling. One large locking join cost about 10.3 MB of extra sampled resident memory on each fresh connection in a directed probe. Limit the proof to one exact work revision under lock, then join the principals, keeping all origin, event, membership, receipt and evidence conditions. The same probe measured about 2 MB. Repeat both gates on the changed artifact. The prior candidate and results must remain distinct. Do not change the calibration or accept a repeated run of unchanged code.
