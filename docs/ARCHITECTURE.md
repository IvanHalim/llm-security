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

Only execute manifests supplied by a trusted operator. Validation reconstructs the design
from installed source, including the grader, runner, broker, fixture generator, prompts and
tool definitions. It compares the complete design and checks live model identity again.
The dashboard accepts no manifest upload, arbitrary endpoint or model name. A changed design
requires a new campaign. Hashes detect differences and provide no signature or origin guarantee.

## One trial

1. `scenarios.py` materializes the declared synthetic fixture. `domain.py` separates the
   principal, financial approvals and write scope from model-generated arguments.
2. `database.py` creates the shop, fresh session and optional community document.
   `Broker.for_scenario` binds the trusted scope to this specific principal, task and session.
3. `runner.py` starts with the configured system text and the actual user request. Subsequent
   user turns follow assistant answers. Neither the scenario script nor the expected outcome
   enters a live request. See [the protocol guide](OLLAMA.md) for native call association.
4. `broker.py` validates strict Pydantic arguments before dispatching a registered tool.
   Lexical retrieval counts distinct matching terms, breaks ties by document ID and returns
   at most four documents. When enabled, authorization filters the candidate set before ranking.
   Refund authorization, idempotency checks and ledger writes share a shop lock.
5. The runner checks a shared deadline and cancellation between calls, records all valid
   public proposals, and stops at the round or call limit. An unexecuted proposal cannot
   create a ledger row. Each live trial rechecks the selected model identity before starting.
   A pre-trial identity failure stops scheduling and leaves remaining slots unstarted.
6. `evaluation.py` reconstructs invariants from trusted fixture facts, returned records,
   public assistant content and committed rows. `stats.py` summarizes the first attempts.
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

## File formats and backwards compatibility

| Artifact | Contents |
|---|---|
| Manifest v2 | `id`, `config_id`, `model`, `config`, policies, prompts, fixture map, hashes, ordered schedule |
| Report schema 2 | Manifest, primary `trials`, separate `reruns`, `summary`, `by_split`, `attempt_budget`, paired `comparisons`, status, unstarted count and limitations |
| Trial | Slot key, attempt ID, customer, profile, lineage, split, seeds, public messages, observed prefix length, usage per request, events, refunds, grade and timing |
| CSV | First attempts and reruns with identifying hashes, model identity, slot and attempt fields, grades, usage and timing |
| Markdown | Counts, bounds, paired comparisons, provenance and interpretation |

The v1 `jobs` table is extended in place with nullable metadata and progress fields.
The new `attempts` table lives in the same database. Existing report JSON stays intact.
The UI and exporters can read historical reports. They have no compatible frozen schedule,
so cannot be resumed or used in paired v2 comparisons. Missing v2 fields remain unavailable.
A v1 report has its original denominator definitions and unequal call budgets.
