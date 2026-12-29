# Structural contract and protected review

## How Relay constrains changes

1. Prefer an invalid state that cannot be constructed. Only `WorkRef` builds scoped Temporal identities. An admitted command binds actor, team, work, role, event and payload. Only the target transaction can append a synthetic note. PostgreSQL keys and forced team policies protect persisted resources.
2. Add structural checks for the places where construction alone is insufficient. AST checks require an annotated `Principal`, resolution and an unconditional grant at the head of `Operations.call`. Critical functions are also matched by complete AST identity. HTTP and MCP entry points cannot acquire new mutation paths or pass client-supplied scope without a review failure. Only approved Temporal adapters can submit or start work with the expected ID expression.
3. Check real behavior and prove each detector can fail. Review actual denials, concurrency, recovery, replay, browser handoff, generated histories and the bounded model together. A pass count alone says little about risk.

## Exceptions with identities

`python -BS quality/architecture.py` parses and compiles every first-level Python entry point, the entire `shared` and `relay` trees and four launcher, client and fixture tools plus the configuration generator. Syntax errors, linked source, suppression comments, wildcard imports, unsafe dynamic execution and unknown deterministic-workflow imports or call targets fail closed. Documentation, packaging, tests, deployment scripts and embedded probe text do not run through the production AST rules. The release manifest, restricted source scan, operator review and separately pinned verification scripts cover different concerns.

The golden list records rule, source path, qualified lexical symbol and SHA-256 of the full canonical CPython 3.12 AST node without location metadata. It contains **reviewed existing privileged sites**, including imports, methods, SQL literals and complete authority bodies. Statements moved between functions change identity. Whitespace or line shifts alone do not. A multiset detects identical duplicate copies. Removing an optional site reports a retirement and passes. Removing a required boundary fails. A change inside a protected authority function always needs review even if it also removes a site.

| Category | Reason for the reviewed sites |
| --- | --- |
| authority, capability, temporal | Membership, typed construction, scoped read, dispatch, effect, diagnostic and workflow interfaces. Updating a guard changes its reviewed identity |
| sql, statement, indirect | Parameterized PostgreSQL and independent demo SQLite adapters, scoped reads, provisioning, readiness and typed callbacks. Raw dynamic schema setup has a separately pinned SQL file |
| process, network, adapter | Local servers and clients, loopback provider, pinned DSH and SDK interfaces, reviewed CLI transport and fixed diagnostic path. There is no general command facility |
| dynamic | Three existing attribute lookups for CLI and trace metadata. New reflection requires explicit review |

The visitor resolves common import aliases and checks direct and indirect access patterns. Python is dynamic. This linter cannot resolve arbitrary data flow, generated code, monkey patches, database roles, native library behavior, arbitrary syntactic obfuscation or code outside its scope. It does not sandbox a malicious writer. The suppression rule forbids inline bypasses in runtime Python. The mutation tests include aliasing, malformed syntax, SQL, subprocesses, network calls, ID construction, removed membership and changed approval checks. Full test changes require protected review.

## Ratchet and change authority

`quality/floors.json` stores measured covered statements, total statements, covered branches and total branches by file. Integer cross multiplication requires both ratios to hold independently. Denominator reductions need review to prevent dropping untested code to improve a ratio. More covered code elsewhere cannot compensate for a failing file. A previously branchless file needs complete new branch coverage until reviewed. The floor is a reviewed release checkpoint. The runner never rewrites it. A later release should adopt higher repeatable floors after clean runs.

`quality/trust.sha256` binds the architecture checker, golden sites, floors, coverage configuration, model, verification code, tests, critical build scripts, SQL, locks and seed. `quality/PIN` is a local integrity check. CI must compare the manifest to **an independently distributed, immutable digest** before running branch code. The pipeline owner must enforce the check outside the changeable repository, protect the environment variable and immutable preflight, require the job, and limit access to the isolated runner. A forger controlling both the source and trust root can always replace the checker. No repository hosting policy has been installed by this archive.

For a change that needs new authority, require a reviewer other than its author. Submit the specific old and new AST identity, small diff, owning boundary, why an existing adapter does not suffice, abuse case and failing behavioral test. For removed authority, retire its unused identity in the next reviewed policy so it cannot return. For a changed file size or branch floor include exact old and new numerators, denominators and an explained missed-branch diff. Run negative controls on a private candidate and two clean measurements. A separate maintainer accepts only the named entries and file hashes, updates the release pin and rotates the externally managed digest through their change process. Never derive the protected variable from the proposed branch. There is no automatic baseline-update command. A modified test, suppression, lock, policy file or checker cannot silently pass the old protected receipt. An unavailable trust anchor blocks CI, including untrusted forks. A private developer run may use the bundled pin.

## Inputs to the design

The structural ordering and verifier workflow draw on the public [pstack project](https://github.com/cursor/plugins/tree/main/pstack), its [verification guide](https://github.com/cursor/plugins/blob/main/pstack/docs/guide/06-verify-and-ship.md) and the organizer's [published talk notes](https://ai.engineer/talks/O_zcc6Xl12g-all-code-is-slop-except-mine) for Lauren Tan's [talk](https://www.youtube.com/watch?v=O_zcc6Xl12g). Reviewed source blobs were `487a3e1fcf1c1ff41b028d11dd6e94faa31e70e2` and `13d05372c84ca815eaedb213527cbeb3fb79342b`. Relay uses its own implementation and runbook. No third-party skill is required or installed.

## 0.5 change review

The [exact AST delta](delta.json) records 71 added and 25 retired identities against 0.4, including changed bodies counted on both sides. The resulting 496 sites cover 39 modules. No suppression was added. The new `delivery` rule enumerates senders and call sites. The sole namesake exception is the original standalone `Workflow.triage` call to `self.claim`. The call’s AST is still pinned. It has no PostgreSQL or Temporal role.

| Boundary | Change and denial |
| --- | --- |
| `commands` | Move the same four Temporal calls from `submit` to `transmit`. Only inline admission and the outbox pump can call that adapter. Validate member role, original JSON digest, scoped work, ticket consistency and both capacity limits. A direct aliased send or changed update ID fails |
| `delivery` | Pin all ten authority functions, transport imports, SQL calls, scoped actor lookup, attempt fencing, retry and cleanup. Replacing the live-epoch check, returning a payload, or adding a new claim caller breaks the review |
| `api`, `views` | Lifespan starts and stops lanes. HTTP handling passes a validated preference. Authenticated reads use the actor-bound receipt query. A caller cannot supply scope in JSON |
| `activities`, `config` | Receipt observation and terminal success are scoped by digest. Persistent refusal prevents authorization. No additional mock target or workflow effect capability |

Review scope includes all old and new identity hashes in the delta plus complete tests, SQL, both model files, driver and budget verifier in the protected manifest. Five existing floors increase. Activities move from 98/109 to 99/110 statements, retaining 26/34 branches. API moves from 123/128 and 27/28 to 134/136 and 30/30. Commands move from 94/95 and 28/28 to 105/105 and 30/30. Contract moves from 50/52 and 23/24 to 54/56 and 25/26. Views move from 77/79 and 16/18 to 80/82 and 18/20. Delivery starts at 87/91 and 17/20. The initial misses include the 80-second follower timeout, uncertain closed-work fallback and pump exception backoff. Consult the separate coverage JSON for exact release lines. No previous floor or denominator decreased. Maintainer sign-off and installation of a protected CI root are separate release-owner steps.

## 0.6 change review

[The exact 0.6 delta](delta-06.json) records 62 additions and 34 retirements. The 524 sites cover 40 runtime modules. No new suppression or ignored file is allowed.

- `pacing` permits process slots at authenticated dispatch, a transaction turn at submit and health checks at the delivery pump. The full retry calculation, CLI send, worker limits, health gate and failure response bodies are fingerprinted. The CLI still uses the same loopback connection. There is no new external endpoint.
- SQL identities cover sampled database time, team-specific oldest age, the first-attempt predicate, eligibility order, settlement delay and a bounded anonymous inbox probe. The multiline SELECT rule also captures previously unseen literals in the exporter and two team views. No policy or table changed.
- Only the reviewed workflow helper may call the Local Activity API. Its body is pinned in full. The placement mutant deliberately substitutes the note action for admission. Unit tests, generated examples and actual recovered history check the boundary. No new workflow import or nondeterministic operation was allowed.
- The paired guard and the immutable 0.5 totals, driver hashes, frozen design, schedules, outage assertions, exact model and deployment probe enter the protected manifest. A changed policy needs a new external review and pin. A rejected load decision propagates even if the other load check passes.

The external CI root is an adoption requirement. This evaluated candidate records the precise review scope and a local integrity pin. Independent process verification cannot substitute for a maintainer's approval of a new trust anchor.

The 19 protected modules include the new pacing helper at 23/23 statements and 4/4 branches. The API moves to 141/143 and 34/34. Admission authority and commands retain full coverage at 31/31 and 4/4, and 110/110 and 32/32 respectively. The contract moves to 55/57 and 25/26. Delivery moves to 119/123 and 24/28. Investigation moves to 109/118 and 49/60. These are conservative lower bounds. No denominator or ratio was lowered. Compare the separate clean-run branch report for actual misses, including the long follower deadline and exception paths. All previous gates remain mandatory. The unit minimum rises from 50 to 60.


## 0.7 change review

[Exact AST delta](delta-07.json) across 45 modules. The 646 sites include 139 new and 17 retired identities. The old note insertion moves into the receipt adapter. Only the approval method can call its delivery and mirror functions. Only the checkpoint operator can reopen stores. The sole additional workflow start and signal operate the site marker. No extra application process or network adapter was approved. The protected manifest adds the SQL gate, recovery modules, drills and restore model. Check the protected policy digest outside the repository.

All 19 earlier floors remain. Five new floors cover the barrier, checkpoint operator, deployment checks, lineage workflow and target adapter. The two recovery mutants bypass cut equality and revocation respectively. The new 240-second native restore step has a separate budget. Existing timing thresholds, coverage ratios and load reference are unchanged.
