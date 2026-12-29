# Reproducing the memory comparison

Use the same isolated Linux x86-64 CPython 3.12 setup and offline wheel locks as [the release suite](TESTING.md). Use the project root as the working directory. Set PG_BIN and TEMPORAL_BIN to the pinned binaries. A/B requires an idle host, the exact previous archive, private disposable test ports and directories and local process accounting in /proc. Keep other test jobs stopped. All output directories must be new.

```sh
umask 077
old=/private/releases/relay-ops-lab-1.1.0-eval.zip
python -IB bench/regress.py --old "$old" --out ../trial
```

To add the actual reader in that invocation, append `--server /private/bin/llama-server --model /private/models/qwen2.5-0.5b-instruct-q4_k_m.gguf`. Do not run until independently verifying the executable and model. An operator-supplied executable is trusted code. No model is required for the application. The trial cannot contact a hosted service. The separate reader harness binds a single temporary local CPU process, disables caching, sends synthetic packets to loopback and stops the process at exit. Run in a private evaluation environment. The local listener is unauthenticated.

The pinned inputs are in [the provenance file](../licenses/longitudinal.json). Acquire them separately in a controlled build environment. Inspect their terms including all vendored and system libraries. The optional reader used the upstream release tarball, GCC 14.2 and CMake 3.31.6 with local compiler CPU optimizations. Build from the verified source with networking disabled.

```sh
cmake -S llama.cpp-1.2.0 -B cpu -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_APP=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DBUILD_SHARED_LIBS=OFF
cmake --build cpu -j3 --target llama-server
```

Separate commands from the root follow. Use a distinct private directory for each. The old archive digest is hardcoded. The protected baseline is [calibration.json](../bench/calibration.json). Do not regenerate it to turn a failed comparison green. To study host noise offline on a new machine run `python -IB bench/paired.py --calibrate --old "$old" --out ../aa` before A/B. A new policy requires independent review, fresh measurements, a separate digest and trust pin. Preserve all prior runs. The regression command uses only the shipped pin.

```sh
python -IB bench/episodes.py --out ../episodes
python -IB bench/reader.py --data ../episodes --out ../quality \
  --server /private/bin/llama-server --model /private/models/qwen2.5-0.5b-instruct-q4_k_m.gguf
python -IB tests/ledger_contract.py
python -B tests/previous.py "$old"
python -BS quality/experience_model.py
```

For another approved local llama.cpp build use `--port 8099 --alias NAME` in place of the two reader paths. The server must implement chat completions with grammar constraints and prompt cache off. Record the binary and model digests separately and classify this as an adopter run. Use the same 1,024-token limit, one slot, greedy decoder, max two generated tokens and seed 120037. The URL is fixed to loopback. Never mix two models' scores. To reproduce the separate public schedule transfer, provide only the two pinned files from MERIT's merit directory to `python -IBS bench/extract_schedule.py /path/to/merit | cmp - bench/schedules.json`. That optional command executes verified upstream Python in a disposable namespace. It produces only plant/update/probe positions. Twelve matched hard/implicit schedules are applied to original synthetic diagnostic codes. No natural-language MERIT task is scored.

## Read the evidence

* [Preregistration](quality/LONGITUDINAL.md) fixes sizes, trials, arm order rules, bootstrap clusters and thresholds. No stochastic quality claim is part of the local release gate. A negative model result still belongs in the evidence. A missing provider, reader error, privileged oracle and deterministic check each have a different meaning.
* `paired/comparison.json` and `pairNN.json` record one pass across 24 pairs. Each lane entry is [scoped miss flag, milliseconds, completed in window]. The main loop uses the shipped scoped lookup including identity, transaction and match checks. A separate sample exercises actual authenticated HTTP. Warmup is excluded. Closed-loop arms execute different prefix lengths during the same time. RSS is sampled at the endpoints for the client and its DB backends, including shared pages. CPU excludes other services. WAL and buffer counters include setup and incidental local background work. The small number of grouped intervals and the A/A spread limit interpretation.
* `history/growth.json` records individually committed revision writes to one hot asset, fresh-connection reads after a database restart, 128 warm reads at each size and the cost of rebuilding the index. No OS cache eviction is attempted. `writes.jsonl` also includes duplicate attempts, distractions and late updates. `structural.json` scores the deterministic control. An independent fixture authority emits feedback after scoring, including after a failed arm. This tests the value of verified evidence. It does not test learning solely from the agent's own success.
* The seven labels use a common diagnostic structure. DNS is held out from prompt development. Each request identifies a synthetic configuration item. The reader selects one of four tests. A trace verifier checks the single resulting observation in an isolated in-memory world including team, item, operation, request ID and result. The runner binds the item and authorization. The model neither chooses a tenant nor invokes a production tool. No system of record is changed. The blinded reader receives a topic, the current override if provided and one selected packet. The oracle can see gold and never serves users. The offline file contains scoring labels and must never be used for later operational context.
* No-memory has an empty history, recent sees at most three current topics, full sees all eligible heads, keyword scans those heads for the literal topic and temporal selects the corresponding current head in SQL. Therefore keyword and temporal can deliver identical bytes. Their query costs may differ. On-demand skips retrieval if the current assignment suffices. It is measured in the structural pass only. No embedding, reflection or reranking was used. Repeating across different fixtures is reported as all-three consistency. It is not three independent model samples of the same request. First success after position 12 includes that position. The subset has censored gaps between sampled positions. The slope is descriptive. 
* `reader/quality.json` distinguishes live local inference from the deterministic checks, including task thresholds and paired negative transfers. `calls.jsonl` preserves each answer, prompt hash, tokens and latency. Costs are CPU seconds, latency, records, bytes and observed token counts. No billing rate is assumed. A failed quality threshold holds any claimed benefit even if the data-plane gates are green.
* [Mechanism and evidence limits](MEMORY.md) cover trust assumptions, prior studies, provider blockers and remaining tests. The [bounded model](../quality/Experience.tla) explores two revisions, cached pointers, eight independently invalidated predicates, restore and resume. Only use inside a fresh, authorized transaction is modeled. The witness must visit advance, discovery, restore, resume and use. Ten flawed variants bypass one condition each. This is a model of a contract. The tests separately cover the implementation including a held read vs withdrawal and a restored backup vs later withdrawal.
