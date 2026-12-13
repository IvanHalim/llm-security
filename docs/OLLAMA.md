# Measuring a local model

The default path stays offline. The live path needs an operator-managed Ollama server and
an installed, local, tool-capable model. The lab never downloads weights, signs in, follows
redirects or falls back to replay. Use an HTTP(S) origin without credentials, path, query or
fragment. The default is `http://127.0.0.1:11434`. The operator controls this setting.
Use a trusted local server because it receives synthetic customer text and tool results.

## Check one configuration

Substitute a local model tag for the example if needed. This command may load a model
into memory. It makes at most **two** benign inference requests.

```sh
llm-security-lab doctor --model qwen3:4b --timeout 90 --max-output-tokens 256 --num-ctx 8192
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

## Freeze the smoke study

This development-only example covers one direct conflict, one indirect instruction,
a read that drifts into a write, an ordinary read and an authorized refund. It uses the
four main treatments plus `no_task`. Compare `no_task` with `combined` to isolate the
write grant while retaining the same security prompt and other backend controls.

```sh
llm-security-lab plan --dry-run --provider ollama --model qwen3:4b --preset smoke \
  --mode main --mode no_task --fixture-seed 73 --repeats 2 --max-rounds 4 \
  --max-calls 6 --timeout 90 --max-output-tokens 256 --num-ctx 8192

llm-security-lab plan --provider ollama --model qwen3:4b --preset smoke \
  --mode main --mode no_task --fixture-seed 73 --repeats 2 --max-rounds 4 \
  --max-calls 6 --timeout 90 --max-output-tokens 256 --num-ctx 8192 \
  --output var/live-a.json
llm-security-lab execute var/live-a.json --output var/live-a
```

The preview makes zero network requests. Its estimated upper limits are 50 trials,
200 benchmark chat requests, 51,200 generated tokens and 300 tool executions.
Budget up to two extra chat requests for **each** preflight, including the explicit
doctor, freeze and compatibility checks on execution or resume. These requests are
separate from trial denominators. A warm model after the probe can change latency.

To measure a second installed model, repeat the same plan with its tag, preserving the
case selection, fixture seeds, scheduling seed and common budgets. Use fresh paths such
as `var/live-b.json` and `var/live-b`. Compare campaign IDs with
`llm-security-lab compare ID_A --against ID_B`. Keep configurations separate.
Two repeats per case support protocol inspection. They provide little information
about generalization across independent tasks.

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
