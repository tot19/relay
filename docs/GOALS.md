# Watch a synthetic incident

Choose one objective per signal investigation. Report sustained episodes of connection saturation with a recent correlated change, preserve the evidence and leave the next decision to a person. The watch is optional. It runs only in the shared Temporal and PostgreSQL deployment. No agent daemon, scheduler service, real connector or hosted model is required.

## Try it across two clients

Follow the [shared trial setup](../README.md#run-the-shared-trial). Keep `python tools/try_shared.py` running. Closing that launcher deletes its disposable environment. For a persistent evaluation use the [isolated site](ADOPTION.md). To run this handoff automatically, install the verification profiles, set the [test prerequisites](../quality/SKILL.md) and run `python tests/goals_smoke.py`.

1. With the individual operator token for Avi, open **New run**, choose a signal with **Replica lag above target**, and save the investigation link. In **Watch** choose **Set up watch**. Use a margin of 10 percentage points and a 5 second interval. Start it and wait for revision 1. This metric does not qualify.
2. Close that browser. From a second operator session advance the same signal to **Checkout pool saturation**. Alternatively run the CLI below with the incident ID displayed on the work item. Let at least one interval pass.
3. Follow the original link with Dev's Atlas viewer account. Open **Watch** and inspect the finding, metric and change. The synthetic reading is 96 percent against an 85 percent threshold. The work ID, Temporal run, evidence digest and reopen generation bind the result across clients. The activity list distinguishes immediate wakes and durable timer checks. Harbor cannot read it.
4. As Bea, pause the watch. Advance the signal. The cursor stays put and the previous body disappears. Resume to observe the latest revision. A new opening requires two observations of the same **Queue depth alert cleared** revision separated by at least three seconds. Wait until the recent checks say **rearmed**, then send a fresh saturation revision. A faster rebound is deliberately suppressed.
5. End the watch. It cannot be restarted on this work ID. Alternatively on a persistent disposable site run `python multi.py revoke avi` while it sleeps. A different authorized reader sees the pause and no current finding. No approval, note, probe, execution or outbound message follows from a watch. Investigation controls remain separate.

### CLI-only variant

Use the local trial port and the private token directory printed by the launcher. The following creates a fresh synthetic signal and uses its returned work ID. Each command closes its own client. Use a fresh incident name and keys on a second trial.

```sh
export PORT=8765   # replace with the printed loopback port
export TOKENS=/path/to/the/private/trial
relay_trial_client() {
    actor=$1
    shift
    python tools/client.py --port "$PORT" --token-file "$TOKENS/$actor" "$@"
}
W=$(printf '%s' '{"case":"replica","incident":"BP-91","seq":1,"event_id":"episode-91"}' |
    relay_trial_client avi --post signals | python -c 'import json,sys;print(json.load(sys.stdin)["id"])')
printf '{"work_id":"%s","threshold":10,"interval":5,"event_id":"observe-91"}' "$W" |
    relay_trial_client avi --post goals
sleep 6
printf '%s' '{"case":"pool","incident":"BP-91","seq":2,"event_id":"revision-91"}' |
    relay_trial_client avi --post signals
sleep 6
relay_trial_client dev "goals/$W"
printf '%s' '{"operation":"pause","version":1,"event_id":"pause-91"}' |
    relay_trial_client bea --post "goals/$W/control"
relay_trial_client dev "goals/$W"
```

## Named reviews

[Decision lifecycle](OPERATOR.md) describes a finding, deferred check and the separate in-app inbox. Enter an independent lead on creation, or use assign to change future ownership. The only named decision is review of a still-outstanding synthetic note. A watch cannot approve a note or authorize a remediation.

## Contract and delivery

- [REST and MCP](API.md) validate the same individual principal. `POST /api/v1/goals` requires a current unwritten signal and start permission. The body contains work_id, event_id, threshold (1–40 percentage points) interval (4–60 seconds) and optional decision_owner. `GET /api/v1/goals/{id}` requires read access. An authorized source with no watch yields a null goal. A retired view also sets retired. Missing or foreign work yields 404.
- `POST /api/v1/goals/{id}/control` requires the initiating operator or a lead with start permission. Supply operation, current watch version and event_id. Only steer takes threshold. Only assign takes decision_owner. Pause, resume, steer, assign and cancel serialize on the watch row. The first writer advances version. A conflicting writer receives 409 and must refresh. Attempts and changes are separate counters. Commands require exact same actor, role, payload and event ID for replay, scoped to this team and work. A replay returns the original receipt. GET returns current state. The API does not accept deferred watch commands.
- Watch IDs are `relay/{team}/{work}/watch`. The [Temporal Update-with-Start](https://docs.temporal.io/develop/python/message-passing) client passes a digest update ID. Registration rechecks membership and evidence in a transaction. A 200 confirms stored intent. An uncertain 503 requires a GET and exact retry. A definitive rejection after a workflow update needs a fresh event ID after resolving the problem. A rejected empty run may close. Only one registration may ever commit per team and work. A failed workflow with a committed projection requires operator investigation. No automatic transfer of consent occurs.
- Control receipts are durable at the PostgreSQL commit. A best-effort Temporal signal after new evidence or a control shortens latency. It carries no payload or authority. The workflow coalesces notifications into one bit and uses the SDK [durable timeout](https://docs.temporal.io/develop/python/timers) on wait_condition. One activity at a time reads the latest state. Missed intervals produce one catch-up check, with no backlog of historic revisions. An observed wake reason can combine control and incident events. Short-lived intermediate states can be missed.
- The claim records run, cycle, attempt, version, immutable source revision, original actor, event, digest, capture time and deadline. Team RLS, live owner role, source actor, current deployment, policy and three recomputed artifact digests guard the check. Each tool access is revalidated. A second transaction locks the same watch, source and current authorities before publication. A late attempt loses its claim. The generation key, cursor, evidence pointer and bounded activity history commit together. Redelivery cannot append a second recommendation. A client that already received valid data cannot be made to forget it.
- The sole calculation reuses the reviewed **margin** function from 0.8. It recomputes the decision from current fixtures without consulting remembered text, skills or approvals. Require fresh connection utilization, the chosen margin and a correlated change. Metric and change age include elapsed time since capture and are capped at 15 and 60 minutes. A synthetic clear fixture is an explicit reset convention for this single stream. Supersession, role loss, evidence damage, stale observations, incompatible steering, cancellation and restore hide prior content. A later non-qualifying revision alone cannot reopen a generation. The audit count can exceed the number of visible findings.
- Core shared mode reads fixtures directly. With pinned MCP installed and default auto-selection, a check can use in-process FastMCP. Set RELAY_TOOLS=direct for explicit direct reads. The optional DSH provider profile verifies a scoped session and three tool receipts with a deterministic local responder. Advice is discarded. No arbitrary model text can create a finding. A local inference provider for ordinary triage does not control the watch. Optional modules retain their separate license review. Hy-Memory stays off.

## Limits and operations

Each team can register eight live or paused watches. Each watch ends after ten minutes, 120 wakes, 16 charged checks, 4,096 simulated tokens or eight findings, whichever limit applies first. A reservation consumes 256 simulated tokens, including a retry before publication. An unchanged head normally costs no check. A tool claim lasts up to ten seconds. The Temporal activity attempt timeout is twelve seconds. The workflow execution timeout is twelve minutes. At most 24 command records include registration and a reserved cancellation slot. Pausing still consumes calendar time and timer wakes. Pending work can finish computation after cancellation, but cannot publish under the obsolete claim.

Only the latest 12 cycle entries and the current eligible finding are shown. The public read projection retires at 24 hours. Database digests, event receipts and bounded metadata remain until site retirement. Preserve deduplication and restore witnesses when setting physical purge, backup and Temporal retention policies. This evaluation has no automatic secure erasure. A full-site pause and release permanently fences existing watches even on the original site. After a verified recovery, cancel frozen watches and obtain new consent on new investigations. A newer cancellation or changed catalog prevents resurrecting an older cut. Follow [cold recovery](RECOVERY.md). Do not hot-swap a backing store.

Use fresh protocol 12 stores, namespace and queue. The API and worker need permission to signal scoped watch IDs. Keep direct engine access private. The worker must resolve the same fixtures, keys and policy as its peers. The [verification gates](quality/GOALS.md) exercise real local processes. The bounded model represents three heads, two openings, one crash, five reservations and independent authority withdrawals. It checks safety of an abstraction with atomic transaction boundaries. It cannot prove service liveness, production event rates or the implementation. The paired comparison repeats one fixed 16-observation script with three identifiers and clock offsets. The raw comparator checks each input for a connection threshold. Review seconds and tokens are fixture charges. No elapsed labor saving was measured.
