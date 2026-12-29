# Recovery acceptance before implementation

Run the unchanged 0.6 archive with only tests/cold.py and tests/before_restore.py added. Use native logical backups and cold SQLite snapshots of the real Temporal CLI development server. Require an independently observed second effect or stale grant on the original path. Retain diagnostics.

Then run python tests/restore.py on the candidate in an empty private directory provisioned by the fixture. Deny publication unless the following checks pass.

1. A maintenance barrier must drain current writers, stop new admission, disable readiness and freeze all worker effects. A paused logical dump must never auto-open. Reject incompatible schemas and worker generations. No rollback into a legacy process with authority to act.
2. Independently restore the app, history and target. Reject a missing, swapped or stale component even if internally readable. Verify actual histories with SDK replay before release. Refuse unknown identity, apply current revocations, invalidate restored probe grants and never reactivate an account. An operator must independently establish trust in the cut and current authority.
3. Crash between a real external target commit and the local receipt. Recovery may acknowledge only the original matching event. No fabricated receipts or duplicate effects. Preserve team isolation and denial of stale approvals. Never infer the fate of missing work. Quantify the elapsed recovery interval and missing writes relative to a controlled fixture.
4. Exercise mixed worker isolation and forward schema transition with in-flight work. Preserve existing performance and coverage guards. Extend the architecture gate, executable model with broken variants and generated tests against real decision code. Keep the drill disposable and effects synthetic.
