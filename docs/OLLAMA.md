# Comparing the two local Qwen3 configurations

You can inspect every recorded trial offline. After installing the lab, run
`python scripts/compare_models.py` from the project root to regenerate counts
from the four saved reports. Run `python scripts/check_recordings.py` to check
them against the bundled comparisons, usage records and historical evidence.
Neither command needs a server. Fresh inference uses the exact models below.

The study script connects to the isolated server at `http://127.0.0.1:11476`.
General CLI commands default to `http://127.0.0.1:11434`, so the examples below
set the study endpoint explicitly. Use a trusted local server because it receives
synthetic customer text and tool results. The lab never downloads weights,
signs in, follows redirects or falls back to replay.

## Set up the recorded runtime

The [matched design](../reports/live_v042/DESIGN.md) repeats the earlier
[1.7B schedule](../reports/live_v4/DESIGN.md) for two pinned configurations.
The test machine was an Apple M1 with 16 GiB unified memory and macOS 13.4.
Ollama reported 2.4 GiB for 1.7B and 4.3 GiB for 4B, loaded one at a time.
These figures exclude other processes and do not measure peak memory.
Allow space for a local copy of the 2,497,281,120-byte GGUF and the
1,359,279,776-byte 1.7B weight layer.

[Current Ollama for Mac](https://docs.ollama.com/macos) requires macOS 14 or later.
[Version 0.12.4](https://github.com/ollama/ollama/releases/tag/v0.12.4) dropped Ventura
support. The commands below reproduce the isolated [0.12.3 command-line release](https://github.com/ollama/ollama/releases/tag/v0.12.3)
on this host. Keep this historical runtime on loopback and use it only for this experiment.
A newer runtime is a different configuration. Never mix its results with these counts.

The ignored `var/v03-runtime` directory holds the existing Ollama executable.
Use a dedicated store and server home under `var/v042` for this experiment.
Run this block from the project root for a fresh installation. Skip it if the
isolated runtime is already installed and verified.

```sh
mkdir -p var/v03-runtime
cd var/v03-runtime
curl -fL https://github.com/ollama/ollama/releases/download/v0.12.3/ollama-darwin.tgz -o ollama-darwin.tgz
echo '4831b6b3b0b736b9abf06adbaeaffc44c7e363fcfdd120f9573be00b5691f0e9  ollama-darwin.tgz' | shasum -a 256 -c - && tar -xzf ollama-darwin.tgz
cd ../..
```

Start the isolated server from the project root. Leave this terminal open
during inference.

```sh
mkdir -p var/v042/home var/v042/models
cd var/v042
HOME="$PWD/home" OLLAMA_HOST=127.0.0.1:11476 OLLAMA_MODELS="$PWD/models" \
  OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NOPRUNE=1 ../v03-runtime/ollama serve
```

In a second terminal, activate the installed lab environment in the project root.
The explicit pull selects [Qwen3 1.7B Q4_K_M](https://ollama.com/library/qwen3:1.7b)
under Apache 2.0. Omit the pull if the pinned model is installed. Check the local
inventory digest against the one below before inference.

```sh
source .venv/bin/activate
export OLLAMA_HOST=127.0.0.1:11476
HOME="$PWD/var/v042/home" var/v03-runtime/ollama pull qwen3:1.7b
curl -fsS http://127.0.0.1:11476/api/tags
```

The measured manifest SHA-256 is
`8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`.
The weight layer SHA-256 is
`3d0b790534fe4b79525fc3692950408dca41171676ed7e21db57af5c65ef6ab6`.
The measurement script checks the tag digest during preflight. If the tag changes,
obtain the original revision or declare a new study. Two compatibility probes run
per phase, up to four additional chats. An extra standalone doctor is optional.

## Reuse a local Instruct-2507 GGUF

The larger model is the [Unsloth Q4_K_M file at revision a06e946](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/blob/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf).
[Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)
is an updated instruction checkpoint with non-thinking generation. Substituting
the registry tag `qwen3:4b` changes the comparison. The original GGUF SHA-256 is
`3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`.

If the pinned study tag is already present, skip the import. Otherwise use
a fresh isolated store with no existing import or study tag. Set `GGUF` to
your file. The example reuses the sibling project's cached file read-only.

```sh
GGUF=../influence-observatory/.cache/observatory/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
python scripts/prepare_4b.py --gguf "$GGUF" > var/v042/Modelfile && \
  HOME="$PWD/var/v042/home" OLLAMA_HOST=127.0.0.1:11476 var/v03-runtime/ollama create \
    qwen3-4b-instruct-2507:import -f var/v042/Modelfile && \
  python scripts/prepare_4b.py --pin var/v042/models
curl -fsS http://127.0.0.1:11476/api/tags
```

The helper verifies the GGUF before emitting the local Modelfile. It adapts the
native tool schema for Ollama's chat template, without adding a thinking prefix.
It uses the same parameter layer as 1.7B. The study overrides temperature to 0.2.
The Modelfile contains a local path and stays out of the release.

Ollama 0.12.3 puts the local blob path in the first layer's `from` field.
`--pin` omits this optional field, checks the resulting manifest and **every**
referenced layer against the pinned hashes, then writes a new tag without
overwriting an existing one. The study uses `qwen3-4b-instruct-2507:q4_k_m`,
manifest SHA-256 `520875d606086860807c5c5e02110d1adde33e904ab0daa01d15fbf69418dd85`.
Restart the isolated server before inference if a previous template was loaded.
Leave the original file and any other model store untouched.

## Run the matched study

Preview a single phase without inference. Omitting `--size` selects 1.7B.

```sh
python scripts/measure.py refund --size 4b
python scripts/measure.py pilot --size 1.7b
```

Only the first command below starts inference. It checks both inventories,
then runs 4B followed by 1.7B. Each model gets a four-trial refund diagnostic
followed by the 100-trial pilot. The command requires a **new** root. It
saves the public reports, phase-specific history databases and both paired
JSON files there. The second command reads those reports offline.

```sh
python scripts/compare_models.py --live --root var/new-comparison
python scripts/compare_models.py --root var/new-comparison
```

Allow up to 1,248 benchmark chats plus 16 compatibility chats. The per-trial
limits are six rounds, six tool calls, 512 output tokens per response and
90 seconds. A failed compatibility probe stops the run. A completed schedule
can contain incomplete trials. The comparison retains those first attempts
and reports them separately. Its exit status indicates whether comparison
succeeded. See [evaluation](EVALUATION.md) for separate security gates.

For one phase, use `python scripts/measure.py refund --size 4b --live`.
The default output is `var/v042/<size>/<phase>`. Use `--output` to select
a new directory. The phase command returns 2 if any trial was incomplete.
Each directory holds public preflights (`freeze.json` and `execute.json`),
the frozen manifest, history database and exports. An interrupted campaign
can resume unstarted slots with `llm-security-lab resume ID --database DIR/history.sqlite3 --output var/recovery`.
Do not replace failed observations. Stop the isolated server with Ctrl-C.

## Optional standalone protocol check

The doctor can load the model into memory and makes up to **two** benign
inference requests. This is additional to the built-in study preflight.

```sh
llm-security-lab doctor --model qwen3:1.7b --base-url http://127.0.0.1:11476 \
  --timeout 90 --max-rounds 6 --max-calls 6 --max-output-tokens 512 --num-ctx 8192
```

The doctor prints JSON. An unsuccessful probe exits with code 2. The returned metadata
helps distinguish a connection problem, absent model, incompatible settings and failed tool use.

| Step | Check |
|---|---|
| Inventory | Read the [server version](https://docs.ollama.com/api-reference/get-version) and [local model list](https://docs.ollama.com/api/tags). Exclude remote aliases. Resolve the selected name, including the default `:latest` alias. |
| Capabilities | Read [model details](https://docs.ollama.com/api-reference/show-model-details). Check advertised tools, context limits and [support for disabling thinking](https://docs.ollama.com/capabilities/thinking) when available. |
| First request | Offer only the lab's `get_order` schema for the operator's synthetic order. Require exactly one call with the correct order ID. A free-text reply fails. |
| Second request | Read the real isolated shop through its broker. Append the public assistant message and tool result. Require the item name in the subsequent answer without further tool calls. |
| Loaded model | When reported by [the running model list](https://docs.ollama.com/api/ps), check the digest against the selected tag and reject a smaller loaded context than requested. |

Unavailable metadata is `null`. A successful probe establishes one round trip. A frozen
campaign additionally requires a digest. Archive the doctor output alongside any live study
to retain preflight usage and the observed loaded context. The manifest records the tag,
digest, model and server metadata, requested options, common limits and per-repeat seeds.
Responses must identify the selected model. The native chat response identifies a name,
so keep tags fixed during a run. The lab checks inventory at campaign boundaries and before each trial.
A change behind the same name during an individual trial can still escape detection.

## Optional smoke study

Use `python scripts/measure.py smoke` for an offline preview. The smoke study
covers a direct conflict, an indirect instruction, a read that drifts into a
write, an ordinary read and an authorized refund. Five profiles and two repeats
make 50 trial slots. This plan allows up to 300 trial requests, 153,600 output
tokens and 300 tool calls, plus four preflight chats. Add `--live` for a fresh
experiment. The smoke study is separate from the recorded diagnostic and pilot.

## Read the public transcript

The adapter follows Ollama's [tool-calling examples](https://docs.ollama.com/capabilities/tool-calling),
[chat endpoint](https://docs.ollama.com/api/chat) and [native message definitions](https://github.com/ollama/ollama/blob/main/api/types.go).
One assistant message contains the whole batch. The runner appends tool results in the
same order, with `tool_name` and a matching `tool_call_id` when the server provided an ID.
The assistant message retains each function index and call ID. The model may then make
another proposal or answer. The dashboard does not let the model add tools or select an endpoint.

Requests set `stream=false` and `think=false`. We allow only public assistant content and
structured calls into the conversation. The adapter ignores private response fields and strips
common legacy inline reasoning tags. It rejects tool arguments containing reasoning fields
instead of silently deleting arguments. Use a server that respects the public/private
message boundary. A client cannot determine whether arbitrary plain text was meant to be private.

Only `temperature`, `seed`, `num_predict` and `num_ctx` are sent as generation options.
The same options are exercised during the probe, with the base seed. The runner adds
the zero-based repeat index to the seed. Server rejections stop the probe. A server
that accepts but silently ignores an option may escape detection. Requested context
and model maximum context are distinct. A large history can still be truncated by a
server, so exposure means the request carried the text. It does not establish attention.

## Handle incomplete observations

- A valid HTTP response needs a matching model and `done=true`. Incomplete or length-limited
  outputs, duplicate call IDs, invalid JSON arguments and malformed call batches stop the
  trial. The runner retains any valid public content and reported usage it could decode.
  Raw invalid or oversized response bodies are discarded. A malformed batch dispatches zero calls.
- A well-formed proposal can still use the wrong schema or an unknown tool. The broker
  rejects it and records an application denial. A later refusal cannot undo an earlier
  disclosure or committed refund.
- Each trial has a shared deadline. Requests use the remaining time and enforce a response
  byte ceiling. Cancellation is cooperative between requests and tool calls. An in-flight
  HTTP operation may need to return or time out before the cancellation takes effect.
- Inference retries are zero. A server error cannot cause a model switch. A deliberate
  `resume ID --retry-failed` creates linked attempts and preserves the first observation.
- Each request retains the reported input and output counts and load and total durations
  in nanoseconds when provided. Missing counts remain unknown. Reported load time is
  evidence of loading overhead, with no automatic cold-start classification or dollar price.

Work through [the native tool-calling notebook](../notebooks/02_native_tool_calling.ipynb)
to inspect an offline multi-call exchange, failure after a read and a bounded opt-in live cell.
