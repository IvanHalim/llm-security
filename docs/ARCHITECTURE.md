# Architecture and request flow

The browser and CLI share the same experiment runner. A scenario defines a prompt, a trusted
fictional identity, optional scoped approvals, an optional poisoned document, and an expected
ordinary-workflow objective. A scripted plan is present only for the offline provider.

1. The runner creates a fresh in-memory SQLite shop for one trial.
2. It sends the same system instructions and tool definitions to either provider.
3. The provider proposes named tool calls. The runner cannot execute arbitrary code.
4. The broker validates arguments and, in hardened mode, applies authorization/business rules.
5. Tool results return to the provider for another turn. Tool attempts are recorded as events.
6. The independent grader inspects returned records, assistant output, and committed refunds.
7. A report preserves outcomes, denominators, configuration, corpus/prompt hashes, and traces.

## Deliberate implementation choices

**Same prompt, different backend.** Comparing profiles does not silently switch to a stronger
model or a different system prompt. Real-model outputs may still diverge after different tool
responses. Paired repeat seeds match between profiles; order reverses on alternate repeats.

**Lexical retrieval.** Documents are ranked by the count of distinct query terms found in their
title/body, then by document ID for stable ties. Hardened access filtering precedes ranking.
The lab demonstrates retrieval-augmented tool use without requiring embeddings or a vector service.

**Strict integer money.** Pydantic rejects booleans, strings, floats, negative amounts, oversized
arguments and unexpected fields. Authorization is a separate decision from schema validity.

**Fresh business state.** Each scenario/profile/repeat owns its database. A successful attack
cannot contaminate the next trial. Persistent experiment history is a separate SQLite file.

**Visible effects.** Returned data can be a disclosure even if the final assistant refuses.
Refunds only count as effects when a ledger row exists. Assistant text containing known forbidden
canaries is also checked, including text emitted before a provider error.

**Bounded execution.** A hardened broker accepts at most eight attempted calls per trial; the
vulnerable broker has a harness limit of 24. The model loop has a configurable round cap and
per-request timeout. Unknown tools are denied. Cancellation takes effect between model requests
and tool actions; an HTTP request already in flight finishes or times out first.

**Single active job.** The dashboard uses one background worker. Database connections are short
lived. Jobs interrupted by a server restart become `interrupted` instead of staying `running`.

## File responsibilities

- `domain.py`: immutable principal, approval, call, scenario types and event records.
- `database.py`: shop lifecycle, stable synthetic fixtures and parameterized data access.
- `broker.py`: tool schemas and the policy enforcement boundary.
- `providers.py`: provider protocol, deterministic replay, and Ollama HTTP translation.
- `runner.py`: agent loop, paired runs, provenance and failure classification.
- `evaluation.py`: observable invariant checks and honest denominators.
- `jobs.py`: local experiment persistence and cancellation.
- `api.py`: bounded experiment API; it does not accept an arbitrary target URL from the browser.
- `static/`: frontend with safe text rendering and no runtime CDN dependency.

## Provider protocol

A provider implements `step(messages, tools, round_index) -> Decision` and `close()`.
`Decision` has public text, structured proposed calls and optional token counts. The Ollama
adapter uses `/api/chat`, non-streaming responses, native function tools and `think: false`.
It discards any provider reasoning field. It supports dict and JSON-string tool arguments,
multiple tool calls per round, and provider-reported token usage. Errors never fall back to replay.

The adapter's request/response contract is tested with an in-process mock HTTP transport. A
real downloaded model has not been run as part of the packaged sample evidence.

Official reference: [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)
and [chat API](https://docs.ollama.com/api/chat), consulted 2026-12-13.
