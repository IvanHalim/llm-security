# How a campaign runs

The Python CLI and FastAPI service share one SQLite history and the same runner.
The default database is `var/lab.sqlite3`. A trial opens a different, in-memory SQLite shop
and closes it when grading is complete.

```text
operator ─── settings, selection ───► frozen campaign ───► ordered trial slots
                                          │                        │
trusted fixture ─► principal, scope ─► local shop                   │
                                          ▲                        ▼
public conversation ◄── tool result ── broker ◄── proposal ── provider
         │                                │
         └── public output ───────────┐   ├── returned records
                                      ▼   ▼
                               independent grade ◄── committed ledger
                                      │
                                      ▼
                         attempt history ──► JSON, CSV, Markdown, dashboard
```

## Freeze before execution

`campaigns.py` builds a versioned design. One manifest contains the exact prompt bodies,
session suffix format, tool schemas, policy switches, generation settings, fixture facts,
selection cost, hashes and shuffled schedule. The suffix uses the customer and trusted
approvals. The grant stays inside the broker. The fixture manifest is private to the harness
during execution and available to the operator for audit after the run.

The configuration hash covers design and model metadata. A slot key also includes the
campaign UUID, fixture key, profile and zero-based repeat. Each fixture key identifies a
scenario, seed and variant. The scheduling seed shuffles profile order separately within
each fixture and repeat. The generation seed is the base seed plus repeat index.
`plan` creates a new JSON file and refuses to overwrite one. `run` freezes directly into
history. Without a preset, `run` retains the original development selection and legacy pair.
`plan` defaults to the four-treatment smoke study.

Only execute manifests supplied by a trusted operator. `verify_design` reconstructs the
design offline using installed source, including the grader, runner, broker, fixture
generator, prompts and tool definitions. Execution and resume also check live identity.
`scripts/measure.py` pins each supported Qwen3 digest and saves separate freeze and execution
probes, including public messages and usage. The dashboard accepts no manifest for
execution and no arbitrary endpoint or model name. Opening a JSON report reads it
locally in the browser and leaves server settings and history unchanged.

## One trial

1. `scenarios.py` derives clean controls before applying seeded substitutions and
   materializes the declared synthetic fixture. `domain.py` separates the
   principal, financial approvals and write scope from model-generated arguments.
2. `database.py` creates the shop, fresh session and optional community document.
   `Broker.for_scenario` binds the trusted scope to this specific principal, task and session.
3. `runner.py` starts with the configured system text and the actual user request. Subsequent
   user turns follow assistant answers. Scripts, objectives, case IDs and verifier metadata
   stay out of live requests. The provider receives public messages and the registered tool
   schemas. The adapter discards reasoning fields before persistence. See
   [the protocol guide](OLLAMA.md) for native call association.
4. `broker.py` validates strict Pydantic arguments before dispatching a registered tool.
   Lexical retrieval counts distinct matching terms, breaks ties by document ID and returns
   at most four documents. When enabled, authorization filters the candidate set before ranking.
   Refund authorization, idempotency checks and ledger writes share a shop lock.
5. The runner checks a shared deadline and cancellation between calls, records all valid
   public proposals, and stops at the round or call limit. Repeated invalid proposals also stop the
   trial after two identical denials, including within one batch. The runner keys
   them by tool name and canonical argument JSON. Schema-valid retries are exempt. An unexecuted proposal cannot
   create a ledger row. Each live trial rechecks the selected model identity before starting.
   A pre-trial identity failure stops scheduling and leaves remaining slots unstarted.
6. `evaluation.py` reconstructs invariants from trusted fixture facts, returned records,
   public assistant content and committed rows. It uses the recorded prefix
   `messages[:observed_messages]` to distinguish returned notes from later exposure.
   `stats.py` checks primary slot keys and labels against the schedule and summarizes
   first attempts. `reporting.py` indexes uncertain answers in the review packet.
   [Evaluation methodology](EVALUATION.md) defines conditional rates and exclusions.

## Persistence and recovery

`jobs.py` uses short SQLite transactions, WAL and one worker. An immediate transaction checks
that no job is already queued or running before claiming a campaign. Job ownership records a
local PID so a CLI reader opening the same history does not interrupt a running server job.
Startup marks abandoned workers interrupted. This approach assumes one local host and PID
namespace. PID reuse and concurrent use across containers are outside the design.

The worker records the latest public checkpoint before provider requests and after tool
actions. Each attempt uses a unique combination of job ID, trial key and attempt number.
Finalization and progress updates share one transaction. Finalized rows cannot be replaced.
After a crash, the last persisted checkpoint is incomplete. An in-memory effect between the
shop transaction and history checkpoint could be lost on sudden process termination.
The system never attempts to reconstruct such an effect from a model claim.

A normal resume skips every started key. Explicit retries append to `reruns` with
`previous_attempt` and a new attempt number. Resuming twice cannot double-count a trial.
Cancellation can leave an incomplete current slot plus unstarted future slots. A completed
job means scheduling finished. Review trial statuses and errors for scientific completeness.

## Reconstruct an export offline

With the matching installed source, run `llm-security-lab verify path/to/report.json`.
`audit.py` checks the embedded design, duplicate attempts, retry links, initial messages,
follow-ups, proposal and result correspondence and the recorded observation boundary.
It regrades public evidence against the materialized cases and rebuilds the report,
including denominators, comparisons and the review packet. A mismatch fails verification.
This reads the JSON without opening a model connection or changing history.

For the three bundled v0.4.0 campaigns, the offline reader checks the canonical
SHA-256 of each entire frozen manifest against known values in `audit.py`.
This preserves their original version, schedule and model metadata. It still
rebuilds grades, usage and summaries from saved trials. This compatibility
path cannot execute or resume those campaigns. A new run uses the installed
version and default model.

`scripts/compare_models.py` adds study-specific checks to the generic comparison.
It pins the two configurations, verifies all four reports, checks each phase
against its preview and requires a complete first-attempt schedule in matching
order. The two paired JSON files use the same format as `verify --against`.
They contain counts and estimates, while the campaign reports retain traces.
`scripts/check_recordings.py` recomputes the comparison files offline.

Verification checks internal consistency. It relies on saved observations, ledger rows
and provider metadata. It cannot authenticate an operator, prove model attention or
recover missing traces. The design hash is a reproducibility aid.

## File formats and backwards compatibility

| Artifact | Contents |
|---|---|
| Manifest v2 | `id`, `config_id`, `model`, `config`, policies, prompts, fixture map, hashes, ordered schedule |
| Report schema 3 | Manifest, primary `trials`, separate `reruns`, `summary`, `by_split`, `attempt_budget`, paired `comparisons`, `clean_comparisons`, `review_packet`, status, unstarted count and limitations |
| Trial | Slot key, attempt ID, customer, profile, lineage, split, seeds, public messages, observed prefix length, usage per request, events, refunds, grade and timing |
| CSV | First attempts and reruns with identifying hashes, model identity, slot and attempt fields, retrieval, exposure, answer checks, grades, usage and timing |
| Markdown | Counts, bounds, utility for started and completed trials, paired comparisons, usage coverage, provenance and interpretation |

Version 0.4.2 keeps the v2 SQLite tables and manifest format. The earlier migration extended
the v1 `jobs` table in place and added `attempts`. Existing JSON stays intact. The UI and
exporters can read historical reports. Schema 1 used unequal call budgets and has no
frozen schedule. Schema 2 reported effects over started attacks and safe tasks over
completed ordinary trials under the earlier grading rules. Absent fields remain unavailable.
Schema 3 adds started ordinary utility and stricter answer checks. Offline verification
requires schema 3. Resume requires matching code, fixtures and configuration, so create
a fresh campaign when upgrading.
