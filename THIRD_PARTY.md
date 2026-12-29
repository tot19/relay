# Provenance and adoption review

Relay's original source, documentation and synthetic fixtures are licensed under [Apache-2.0](LICENSE). [NOTICE](NOTICE) applies. The archive carries no third-party runtime, service image, compiled executable, model weights, copied harness code or credential. Separate installations retain their own terms. The following is technical evidence for an adopter's review. No blanket license approval or security certification is implied.

## Machine-checked Python profile

[application.json](licenses/application.json) identifies each required wheel for Linux glibc amd64 CPython 3.12, its exact artifact URL and SHA-256, declared SPDX license, METADATA hash and bundled license file hashes. The rules-only app uses 12 distributions. `tools/check_profile.py` checks the lock, TSV, machine profile and an explicit allowlist. `ci/profile.sh` uses a fresh isolated environment, exact wheels, `pip check` and installed-version equality. `pip`, `setuptools` and `wheel` are considered build tools. `--image-scan` compares every Syft type, name and version in the core layout with the separate base and Python inventories. Failure requires reviewing the exact input and updating the gate with evidence. `--generate --wheelhouse "$RELAY_WHEELS"` prints a candidate for review. A matching distribution declaration is limited evidence about bundled native and platform components.

## Runtime and test inventories

The tab-separated files in `licenses/` include versions and artifact identities. Python rows are linked to hashed wheel URLs. Native scans include package URLs, detected path, license evidence, screening flags and advisory identifiers if returned. Multiple entries can belong to different binaries. The vertical bar separates reported labels, without expressing a legal choice of licenses. The `inspect` flag means no listed exception matched the heuristic. It does not mean clearance.

| Inventory | Entries | Scope |
| --- | ---: | --- |
| [runtime-python](licenses/runtime-python.tsv) | 12 | Shared CPython packages including transitives. Declared MIT, BSD-3-Clause, Apache-2.0 or PSF-2.0 |
| [base-python](licenses/base-python.tsv) | 113 | CPython 3.12.16 slim Bookworm manifest from the OCI build. 95 copyleft flags, including two MPL flags. Six embedded launcher payloads under review |
| [sdk-cargo-lock](licenses/sdk-cargo-lock.tsv) | 377 | Temporal wheel's full bridge Cargo.lock, including target-specific and build entries. Actual linking may be narrower |
| [runtime-postgres](licenses/runtime-postgres.tsv) | 159 | PostgreSQL 16.16 Bookworm Linux amd64 image. 136 rows flag possible copyleft, including one MPL row. Four include custom terms |
| [runtime-temporal](licenses/runtime-temporal.tsv) | 729 | Temporal auto-setup 1.29.7 Linux amd64 image. 14 possible copyleft rows, 10 MPL rows. Seven build-local entries traced to upstream sources |
| [trial-temporal](licenses/trial-temporal.tsv) | 181 | Temporal CLI 1.11.0 including embedded OSS server for native tests. One unresolved metadata entry |
| [optional-python](licenses/optional-python.tsv) | 36 | Optional DSH, MCP, Bedrock and OIDC locks, including overlapping transitives |
| [test-python](licenses/test-python.tsv) | 4 | Playwright test lock, including transitives |

**Decision required before deployment.** Select and clear the exact OS, interpreter, server, toolchain, image, wheel and plugin builds. Do not deploy a profile whose dependencies conflict with your licensing policy. GPL, LGPL and MPL terms can permit internal use while imposing obligations on distribution or modifications. They are not permissive licenses. Copyleft flags, exceptions, combined labels and package-level notices require individual review. No required commercial service, proprietary model, subscription, key or hosted control plane was identified. Unknown entries remain open. Source-available and proprietary integrations are excluded from the required path. Review all advisories for actual reachability before network exposure.

- [Temporal SDK Python 1.38.0](https://github.com/temporalio/sdk-python/blob/1.38.0/LICENSE), [OSS Server 1.33.0](https://github.com/temporalio/temporal/blob/v1.33.0/LICENSE), [OSS Server 1.29.7](https://github.com/temporalio/temporal/blob/v1.29.7/LICENSE), [CLI 1.11.0](https://github.com/temporalio/cli/blob/v1.11.0/LICENSE) and [Docker builds](https://github.com/temporalio/docker-builds/blob/0f82498d9dd5924950dce97d63d1d2e7aca6657b/LICENSE) have MIT top-level licenses. The verified CLI and server acquisition hashes are documented in [setup](docs/ADOPTION.md) and the two digest-pinned Compose image references are in [compose.yaml](deploy/compose.yaml).
- The SDK wheel includes `temporalio/bridge/Cargo.lock` with SHA-256 `341470b09e91b501d6872714bfd239ecd5fd44f6bd365816061ab66da6ef4d91`. Its [pinned Rust workspace](https://github.com/temporalio/sdk-rust/blob/7b3b3f47bfa49240a5bb07ed328ab277860ad3f6/LICENSE.txt) is MIT. Crates `nexus-rpc` and `nexus-rpc-macros` 0.1.0 were verified against the lock checksums and their MIT files. `option-ext` 0.2.0 has a verified MPL-2.0 text. The two `r-efi` entries offer Apache-2.0 or MIT alternatives to LGPL. Preserve all relevant notices. Review the final target's actual linked code.
- The [auto-setup build tree](https://github.com/temporalio/docker-builds/tree/0f82498d9dd5924950dce97d63d1d2e7aca6657b) explains the pseudo-version `v0.0.0-20260611151627-0f82498d9dd5`. Its submodules were checked against the [server](https://github.com/temporalio/temporal/blob/1f74f0c8e9935980d92a39069185671bbbba7c7e/LICENSE), [CLI](https://github.com/temporalio/cli/blob/b89f8f8df0ffb5fb1820d801c15f7aec3768e513/LICENSE) and [tctl](https://github.com/temporalio/tctl/blob/b2ac63ff7f63e0529264c40a77928cdb33389b18/LICENSE) MIT texts. SHA-256 in that order is `6aab9afd99ceb1dcaf6a0d91386b46baef9bce17ae4006044e0f231e31430b69`, `692992f9a78f825b332d03f9b98aeb6cd5823ae884572af02e79f17327aa0612` and `aae1ff59c2fa51441b75d78a1e4f5d320b7034b028e2b0d273cd05caa9086f8e`. Both the [image CLI](https://github.com/temporalio/cli/blob/b89f8f8df0ffb5fb1820d801c15f7aec3768e513/go.mod) and [trial CLI](https://github.com/temporalio/cli/blob/956fa894aeadb1b4697efa33d41fe0eaa71878c1/go.mod) resolve `cli/cliext` locally via `./cliext`. The trial CLI license hash matches the image CLI.
- [nexus-proto-annotations v0.1.0](https://github.com/nexus-rpc/nexus-proto-annotations/tree/e558d6edaf84e280dddfc87b5b8ce1662f66ac8b) in the trial CLI has no clear grant in the checked tree or source headers. Keep this entry at `NOASSERTION` pending legal review. The Compose Temporal image includes MPL-2.0 MySQL driver code even with PostgreSQL selected, and other MPL components. Choose and inspect the exact upstream services or native builds for the cluster separately.
- [CPython v3.12.16](https://github.com/python/cpython/blob/v3.12.16/LICENSE) has PSF-2.0 and historical notices, SHA-256 `3b2f81fe21d181c499c59a256c8e1968455d6689d269aa85373bfb6af41da3bf`. The base image contains [pip 25.0.1's vendored distlib 0.3.9](https://github.com/pypa/pip/blob/25.0.1/src/pip/_vendor/vendor.txt) with [PSF-family package notices](https://github.com/pypa/pip/blob/25.0.1/src/pip/_vendor/distlib/LICENSE.txt) of SHA-256 `808e10c8a6ab8deb149ff9b3fb19f447a808094606d712a9ca57fead3552599d`. These do not independently verify the provenance of six embedded Simple Launcher 1.1.0.14 Windows binaries. The base inventory retains `NOASSERTION` for them. They are unused by Linux. Review pip's other vendored packages as well, including MPL certifi. Debian includes GPL and LGPL programs. The packaged app does not depend on running pip.
- [PostgreSQL 16.16](https://github.com/postgres/postgres/blob/REL_16_16/COPYRIGHT) uses the PostgreSQL License. The tested source tarball COPYRIGHT digest was `3d6af92ff8a4c2cdf69afb1cf44edea727922f5cd0cf8b5f72b11cdecac8fdfd`. Debian's binary package metadata includes additional license labels. [gosu 1.20](https://github.com/tianon/gosu/blob/1.20/LICENSE) declares Apache-2.0 and the [statsd client pin](https://github.com/cactus/go-statsd-client/blob/cb0885a1018c/LICENSE.md) has MIT terms.
- [CPython 3.12](https://docs.python.org/3.12/license.html) includes PSF and bundled notices. The offline demo uses the [SQLite public domain engine](https://sqlite.org/copyright.html). No server is needed for the one-person demo.

## Optional profiles

The [DSH SDK](https://pypi.org/project/deepseek-harness-sdk/0.3.0rc2/) and [runtime](https://pypi.org/project/deepseek-harness-runtime-bin/0.3.0rc2/) declare MIT. Both wheel LICENSE hashes are `ebb4f09972aee8608be255debaf78451a68e95c290f55c240dec2ecfa16ea6be`. Review the runtime's `THIRD_PARTY_NOTICES.md` with SHA-256 `bfec7ef19267a374b551bdc66cdc8797d3eb8f887a1d75b91c4887657d55ed50`. Its installed file list contains the compiled Linux SDK executable, a ripgrep sidecar, wrappers and a downloads manifest. No optional engine payload was downloaded by this project. A file listing cannot establish the contents of a bundled executable.

- The notice assigns MPL-2.0 to `@deepseek-ai/libreoffice-kit`, its WASM package and six Darwin, Windows and glibc Linux platform packages. The engine and conversion plugins are not configured or required here. Review [corresponding source and notices](https://github.com/deepseek-ai/dsh-libreoffice-kit) if enabled. DOMPurify offers an Apache-2.0 alternative. Upstream identifies `eslint-plugin-sonarjs` and `lightningcss` as development-only LGPL and MPL tooling.
- The same upstream notices disclose Anthropic agent SDK 0.3.263 and Claude Code 2.1.263 platform payloads with separate terms. Their redistribution and service rights cannot be inferred from DSH's MIT declaration. They are not invoked, installed separately or required. Keep this entire optional binary adapter outside a permissive-only deployment until its exact bundled contents and rights are approved. The optional MCP installation includes `certifi` with MPL-2.0. Review native components embedded in cryptography and other wheels separately.
- [OpenShell v0.1.14](https://github.com/ai-openshell/openshell/blob/v0.1.14/LICENSE) and [Agent Sandbox v1.0.15](https://github.com/kubernetes-sigs/agent-sandbox/blob/v1.0.15/LICENSE) declare Apache-2.0. Only the former's offline CLI linter ran here. Runtime images, Helm dependencies, CNI, Kata and probe base are separate approval gates. [llama.cpp v1.2.0](https://github.com/ggml-org/llama.cpp/blob/v1.2.0/LICENSE) is MIT. The model, tokenizer, native accelerators and model-server build are separate decisions. No weight license is asserted.

## Build and test tools

Packaging and standard tests use only CPython. Optional UI verification used [Playwright 1.62.0](https://pypi.org/project/playwright/1.62.0/) and [@sparticuz/chromium 158.0.1](https://www.npmjs.com/package/@sparticuz/chromium/v/158.0.1) providing Chromium 158.0.8127.0. The wrapper declares MIT. Chromium has its own third-party notices. Formatting used Ruff 0.14.4 and Prettier 3.10.3, both MIT. [Syft 1.38.0](https://github.com/anchore/syft/releases/tag/v1.38.0) is Apache-2.0. The Linux amd64 release tarball hash was `bc664debb00db1b9b4b9dae4ba1a29d99621e33b641b94b78b9048374b812a3d`. These are separately acquired tools. No build environment binaries, packages or operating system are included.

### Verification dependencies added for 0.4

The separate [quality lock](requirements-quality.lock) and [exact wheel evidence](licenses/quality.json) cover coverage.py 7.13.4 and sortedcontainers 2.4.0 under Apache-2.0, plus **Hypothesis 6.151.9 under MPL-2.0**. The MPL testing dependency requires its own review. It is absent from the core installation and image. The full verification environment also exercises the separately reviewed optional profiles, including the DSH binary and its upstream restrictions. No third-party executable, model or test wheel is bundled.

The [TLA+ tools release v1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0) is a separate verification tool. The upstream [project license](https://github.com/tlaplus/tlaplus/blob/v1.8.0/LICENSE) is MIT. The observed license file SHA-256 is `3fa3a845ce5eb7b9b3508701dc1aa4d084b6b2c27cbae8cd44d277d10ee411bf`. [The runbook](quality/SKILL.md) pins the JAR digest. Treat bundled libraries, the operator's Java 21 distribution, Node.js 24, Chromium, native tools and host packages as separate review surfaces. OpenJDK typically includes GPL-2.0 with the Classpath exception. This project makes no transitive permissive claim for the test toolchain.

### Additional build-only tools

| Exact release or source | License | Verified Linux amd64 artifact SHA-256 |
| --- | --- | --- |
| [Helm v3.19.0](https://github.com/helm/helm/blob/v3.19.0/LICENSE) | Apache-2.0 | `a7f81ce08007091b86d8bd696eb4d86b8d0f2e1b9f6c714be62f82f96a594496` tarball |
| [kubeconform v0.7.0](https://github.com/yannh/kubeconform/blob/v0.7.0/LICENSE) | Apache-2.0 | `c31518ddd122663b3f3aa874cfe8178cb0988de944f29c74a0b9260920d115d3` tarball |
| [Kubernetes JSON schemas](https://github.com/yannh/kubernetes-json-schema/blob/d1c4696e4196b30341bd6831f1eaead0585ce936/LICENSE) | Apache-2.0 | [Five 1.33.0 standalone-strict files](ci/schemas.sha256) |
| [crane v0.20.6](https://github.com/google/go-containerregistry/blob/v0.20.6/LICENSE) | Apache-2.0 | `c1d593d01551f2c9a3df5ca0a0be4385a839bd9b86d4a76e18d7b17d16559127` tarball |
| [umoci v0.6.0](https://github.com/opencontainers/umoci/blob/v0.6.0/COPYING) | Apache-2.0 | `b51c267ec394499e42c6fde47f240b7b7dba57ea49df0b5acd304378b82a3b71` executable |

Build utilities run outside Relay. GNU tar is a GPL build tool. Scan the build host separately. Retain exact notices for all chosen tools, chart dependencies and any final image. No binary or weight is distributed in the source ZIP.

## Regenerating the inventories

On a connected review host create pip reports with `python -m pip install --dry-run --ignore-installed --report report.json` followed by every applicable `-r` option. Supply all five locks. Use a matching platform and wheel hashes. Install the shared wheel in a clean venv. In an empty scan directory with `SYFT_CHECK_FOR_APP_UPDATE=false`, run the following with the approved `PG_IMAGE` and `TEMPORAL_IMAGE` values copied from Compose and absolute paths for `VENV` and `TEMPORAL_BIN`.

```sh
syft scan "registry:docker.io/library/python@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7" --platform linux/amd64 -o syft-json=python-image.json
syft scan "registry:$PG_IMAGE" --platform linux/amd64 -o syft-json=postgres-image.json
syft scan "registry:$TEMPORAL_IMAGE" --platform linux/amd64 -o syft-json=temporal-image.json
syft scan "dir:$VENV/lib/python3.12/site-packages/temporalio" -o syft-json=sdk-native.json
syft scan "file:$TEMPORAL_BIN" -o syft-json=cli.json.scan
python "$PROJECT/tools/inventory.py" . --reports report.json --lookup --out reviewed
```

The optional build-only lookup submits public Go and Cargo package coordinates to deps.dev for declared licenses and any associated advisories. Omit `--lookup` to use the locally mirrored `public-licenses.json` cache or leave unclassified fields unresolved. No runtime code calls the lookup service. Syft findings, registry reports and advisory results change over time. Recheck official source pins, nested artifacts, SPDX expressions, licenses and current vulnerabilities for each release. Retain required texts and corresponding sources for any binary distribution.

## Memory review

The [machine-readable upstream review](licenses/memory.json) pins Tencent-Hunyuan/Hy-Memory and the corresponding PyPI wheel separately. No optional memory package enters a runtime, image or test lock. The [provider assessment](docs/KNOWLEDGE.md) records source differences and unresolved build, offline and license gates.

## Optional model transports

The [exact Bedrock inventory](licenses/bedrock.json) adds five wheels for the optional worker and verification profiles. The [hash lock](requirements-bedrock.lock) includes Botocore 1.45.9 (Apache-2.0), jmespath, python-dateutil, tzdata and urllib3. The audit compares actual PyPI wheel, license, NOTICE and packaged CA bundle digests. Review bundled material including the Mozilla-derived certificate collection and third-party notices separately for redistribution. Chat Completions uses the existing HTTPX dependency. These components do not change the required rules profile. AWS and OpenAI services have their own access, data, retention, billing and model terms. No service rights, weight licenses or self-hosted inference binaries come with the source. The protocol doubles are project test code. See [provider constraints](docs/PROVIDERS.md).

## Version 1.2 memory evaluation

See [the separate trial inventory](licenses/longitudinal.json). The only derived public fixtures are anonymous schedules generated from MIT-licensed MERIT code with [its notice](licenses/merit.txt). No generator code, weights, evaluation engine, external memory package or restricted benchmark data ships in Relay. The separate build tools, OS and transitive terms remain subject to adopter review.
