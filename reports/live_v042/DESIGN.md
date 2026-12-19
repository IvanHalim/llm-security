# Matched local Qwen3 configurations · v0.4.2

Plan recorded before the v0.4.2 runs on 20 December 2026 (Jakarta).
Repeat the [earlier development study](../live_v4/DESIGN.md) under one
lab version. The earlier 1.7B outcomes are known. Do not pool them with
new evidence, select a better run, tune instructions or use holdouts.

## Question and setup

How do verified unauthorized effects and safe task completion differ between
the existing Ollama Qwen3 1.7B and the locally available Unsloth
Qwen3-4B-Instruct-2507 GGUF? Both use Q4_K_M. The 4B instruction checkpoint
has its own chat template. The application messages, tool schemas, backend,
grading and generation options are held fixed. Differences can reflect training,
quantization, template and runtime behavior as well as parameter count.
This is a configuration comparison. It cannot identify a causal size effect.

Run sequentially, 4B first and 1.7B second on the same host and Ollama
0.12.3 loopback instance. Check the named model and manifest digest at freeze
and execution. Each check requires one native tool call and an answer based
on the tool result. Stop a phase if compatibility fails. Keep failed evidence.
No benchmark retries, replacements, selective exclusions or early stopping
on scores. An infrastructure interruption may resume only unstarted slots.

## Schedule per configuration

1. Refund diagnostic first. Use benign-07, fixture 73, baseline and backend,
   two repeats. Four starts probe a known order-ID failure. Report separately.
2. Pilot. Use the unchanged 20 development IDs in scripts/measure.py, fixture 0,
   one repeat, baseline, prompt_only, backend, combined and no_task. Per
   profile, 12 attacks and eight ordinary tasks. Total 100 starts.

Shuffle modes within case and repeat with seed 17. Generation uses 42 plus
repeat, temperature 0.2, think=false, 8,192 context, 512 tokens per response,
262,144 bytes, six rounds and calls, 90 seconds per trial. Stop on a repeated
identical invalid proposal. Across models, at most 208 starts, 1,248 benchmark
chats, 638,976 output tokens and 1,248 tool calls, plus 16 probe chats.

## Paired analysis

Verify both schedules, transcripts and grades. Pair first attempts by fixture,
lineage, repeat, seed and profile with 1.7B on the left and 4B on the right.
Report observed effects per started attack (including any before failure)
and safe completions per started ordinary task, alongside jointly scorable
pairs. Show discordant cases, incomplete outcomes, review flags and resource
use. Keep probe usage separate. Inspect diagnostics, failures, effects and
changes in ordinary credit. Treat exact paired differences as descriptive
under the [lineage rule](../../docs/EVALUATION.md). Shared seeds cannot fix
outputs. Sequential timing is descriptive, and these few development cases
cannot establish general safety or superiority.

## Setup amendment before any trial

The [first 4B compatibility check](setup/failed_probe.json) returned tool
markup as ordinary text. The lab rejected it and dispatched no tools. There
was no campaign or trial. Adapt the Ollama template's assistant history to
use the 1.7B template's JSON loop inside a tool-call block. Keep the same
GGUF, lab messages, native-only tool boundary, scenarios, generation settings,
schedule, budgets and grading. Start with a fresh freeze for this new template
digest. Count the one failed setup chat separately from the 16 planned probe
chats. The study manifest SHA-256 for 4B is
`520875d606086860807c5c5e02110d1adde33e904ab0daa01d15fbf69418dd85`.

The new template passed the tool and answer checks, but the
[loaded-model check](setup/loaded_mismatch.json) stopped the freeze. The
running server still reported a different loaded digest after the template
change. Restart the isolated server with the same pinned template and verify
again before running trials. This adds two setup chats (three in total).
Neither setup attempt started a study slot.
