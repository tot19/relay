# Contributing

Start from a small, reproducible synthetic failure and explain the expected operational outcome. Keep fixtures independent of private systems. Never paste customer records, employee traces, work credentials, private source, confidential prompts or restricted model assets.

1. Run `sh ci/check.sh` in a clean project directory using Python 3.12.
2. Add a fixture or regression test with the change. Keep the expected action and required evidence separate from the provider input.
3. For tool changes, test discovery, scoped reads, a foreign work ID and a forbidden operation. For effects, exercise retries after both an interrupted claim and a lost receipt.
4. Keep the offline starter usable without a package install. Place optional dependencies behind explicit settings. Document the source URL, version and license. Refresh the matching hash lock in a fresh environment and review the full transitive change.
5. Update the public contract, security notes, release file list and test instructions. Run [the applicable suites](docs/TESTING.md). Include observed output and explain any unverified behavior.
6. In a change request, describe user-visible behavior, affected trust boundaries, compatibility, migration, rollback and test evidence. No remote repository or hosted project is assumed.

Use descriptive names, type hints at adapter boundaries and short database transactions. Keep provider calls outside transactions. Browser changes must remain keyboard-usable at mobile and desktop widths. There is no front-end bundler.

By intentionally submitting an original contribution for inclusion in this project, you agree to provide it under the project's [Apache-2.0 license](LICENSE) unless a separate written arrangement applies. Submit only material you have authority to contribute. Preserve upstream notices. Use `SPDX-License-Identifier: Apache-2.0` on new source files where the format allows it. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Quality changes

Begin with the observable failure and its invariant in [the risk matrix](docs/quality/RISKS.md). Prefer a construction that prevents an invalid action. Then enforce structure or types, then verify through behavior. Record commands, negative controls, coverage deltas, ordering assumptions and residual risk. Follow the [protected policy change procedure](quality/SKILL.md) for reviewed identities, test changes and floors. A new exception requires independent security review and a narrowly scoped fingerprint. Never edit a failing baseline to make the current branch pass.
