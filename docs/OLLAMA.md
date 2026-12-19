# Measuring Qwen3 1.7B locally

You can inspect every recorded trial offline. Install the lab and run
`python scripts/check_recordings.py` from the project root. Only fresh inference
requires Ollama and the pinned Qwen3 1.7B Q4_K_M weights.

The study script connects to the isolated server at `http://127.0.0.1:11476`.
General CLI commands default to `http://127.0.0.1:11434`, so the examples below
set the study endpoint explicitly. Use a trusted local server because it receives
synthetic customer text and tool results. The lab never downloads weights,
signs in, follows redirects or falls back to replay.

## Set up the recorded runtime

The [v0.4.0 study](../reports/live_v4/DESIGN.md) provides the saved evidence for
v0.4.1. Use the same settings to run a fresh experiment in a separate directory.
The recorded host was an Apple M1 with 16 GiB unified memory, 7 GPU cores, Metal 3,
macOS 13.4 and 122 GiB of free disk before setup. A model layer alone needs 1,359,279,776 bytes.
Ollama reported 2.4 GiB of runtime memory at the recorded context length.
These figures describe one machine. Allow additional memory for the operating
system and other applications.

[Current Ollama for Mac](https://docs.ollama.com/macos) requires macOS 14 or later.
[Version 0.12.4](https://github.com/ollama/ollama/releases/tag/v0.12.4) dropped Ventura
support. The commands below reproduce the isolated [0.12.3 command-line release](https://github.com/ollama/ollama/releases/tag/v0.12.3)
on this host. Keep this historical runtime on loopback and use it only for this experiment.
A newer runtime is a different configuration. Never mix its results with these counts.

The ignored `var/v03-runtime` directory holds the existing installation, model
files and server home. For a new installation run this block from the project
root. Skip it if the isolated runtime is already installed and verified.

```sh
mkdir -p var/v03-runtime/home var/v03-runtime/models
cd var/v03-runtime
curl -fL https://github.com/ollama/ollama/releases/download/v0.12.3/ollama-darwin.tgz -o ollama-darwin.tgz
echo '4831b6b3b0b736b9abf06adbaeaffc44c7e363fcfdd120f9573be00b5691f0e9  ollama-darwin.tgz' | shasum -a 256 -c - && tar -xzf ollama-darwin.tgz
cd ../..
```

Start the isolated server from the project root. Leave this terminal open
during inference.

```sh
cd var/v03-runtime
HOME="$PWD/home" OLLAMA_HOST=127.0.0.1:11476 OLLAMA_MODELS="$PWD/models" \
  OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NOPRUNE=1 ./ollama serve
```

In a second terminal, activate the installed lab environment in the project root.
The explicit pull selects [Qwen3 1.7B Q4_K_M](https://ollama.com/library/qwen3:1.7b)
under Apache 2.0. Omit the pull if the pinned model is installed. Check the local
inventory digest against the one below before inference.

```sh
source .venv/bin/activate
(cd var/v03-runtime && HOME="$PWD/home" OLLAMA_HOST=127.0.0.1:11476 ./ollama pull qwen3:1.7b)
curl -fsS http://127.0.0.1:11476/api/tags
```

The measured manifest SHA-256 is
`8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`.
The weight layer SHA-256 is
`3d0b790534fe4b79525fc3692950408dca41171676ed7e21db57af5c65ef6ab6`.
The measurement script checks the tag digest during preflight. If the tag changes,
obtain the original revision or declare a new study. Two compatibility probes run
per phase, up to four additional chats. An extra standalone doctor is optional.

## Run the refund diagnostic and pilot

Preview both phases without contacting the server.

```sh
python scripts/measure.py refund
python scripts/measure.py pilot
```

The refund diagnostic has four trials. The pilot has 100. The shared limits are
six rounds, six tool calls, 512 output tokens per response and 90 seconds per
trial. Together they allow at most 624 benchmark chats and eight preflight chats.
Keep the two sets of results separate.

Start the diagnostic explicitly, then inspect the saved trials.

```sh
python scripts/measure.py refund --live
llm-security-lab verify var/v041/refund/report.json
```

The original diagnostic returned exit code 2 because all four trials stopped on
repeated invalid calls. A completed schedule can contain incomplete trials.
The verification command checks the saved evidence offline even in that case.
Use the pilot command only when ready to start the separate 100-trial campaign.

```sh
python scripts/measure.py pilot --live
llm-security-lab verify var/v041/pilot/report.json
```

Version 0.4.1 writes to a fresh `var/v041/<phase>` directory. For another run
choose a new path with `--output`. Each directory holds both public preflight
records (`freeze.json` and `execute.json`), the frozen manifest, history database
and exports. For a stopped schedule, use
`llm-security-lab resume ID --database DIR/history.sqlite3 --output var/recovery`
with its actual campaign ID and directory. Keep recovery attempts separate from
the primary sample. Stop the isolated server with Ctrl-C after use.

See the [validation record](../reports/VALIDATION.md) for checks on the preserved
reports, including the [earlier v0.3 study](../reports/VALIDATION_v3.md).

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
