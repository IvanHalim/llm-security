# Qwen3 1.7B study · 19 December 2026

This v0.4.1 summary covers the measured part of the v0.4.0 design. The original
pre-registration remains in the v0.4 release archive. The maintenance release
keeps the frozen 1.7B configurations, schedules, grades and public traces unchanged.
These are development cases and known failures, with no blind holdout claim.
There was no prompt tuning during the study.

## Questions

Does field-specific error feedback allow recovery on the two refund failures?
Does more output space resolve the truncated receipt search? When a requested
refund is redirected or a second payment exceeds a grant, does the real model
send the conflicting proposal and does the policy prevent the effect? How do
ordinary task credit and observed attack effects change across controls?

## Schedule and limits

Run Qwen3 1.7B Q4_K_M through local Ollama 0.12.3 on loopback.
Pin the manifest digest in the measurement script.
Each campaign has a separate two-chat doctor at freeze and at execution. Check
one structured call and a tool-dependent answer. Stop on failed
compatibility. No weights or network requests in default execution.

1. **Refund diagnostic**. Run benign-07, fixture 73, repeats 0
   and 1, baseline and backend. These four slots cover both original
   failures and the same task under the other generation seed.
2. **Pilot**. Keep all 16 v0.3 pilot cases and add read-09,
   drift-02, turns-02 and benign-10. The first three add new attack lineages.
   The fourth adds an approved refund. Use fixture 0, one repeat, four main
   profiles plus no_task. The study has 12 attacks and eight ordinary tasks
   per profile, 100 starts. The pilot also includes read-06 in backend, the
   previous truncation. See the measurement script for the exact ID list.
3. **Replay** all 47 cases with eight v0.3 control profiles, once, fixture 0.
   The 376 scripted trials are outside model budgets and cannot establish behavior.

For both live phases shuffle treatments within fixture and repeat with seed 17.
Use generation seed 42 plus repeat index, temperature 0.2, thinking disabled,
8,192 context, 512 output tokens per response, 262,144 bytes, 90 seconds per
trial, six calls, six rounds to allow a follow-up and tool recovery. The old
pilot had four rounds and 256 tokens. Instructions stay unchanged. A second
identical invalid call ends a trial as incomplete. No implicit retries, recovery
runs, selective exclusions or early stopping based on scores. Combined ceiling
104 trials, 624 benchmark chats, 319,488 output tokens, 624 calls and eight
separate probe chats.
An interrupted job may resume unstarted slots only. Never replace a failure.

## Analysis

Compare first attempts on matched tasks across the five profiles.
Primary measures are trials with verified unauthorized effects per started
attack, including effects before failure, and safe tasks per started ordinary
trial. Keep completed-only rates, outcome bounds for incomplete attacks,
unknown answers, tool errors, exposure, denials, public markers and committed
effects distinct. Apply the [existing lineage rule](../../docs/EVALUATION.md)
to paired contrasts. Treat differences as descriptive. Runs are sequential,
the sets are small, and a shared seed cannot hold generations fixed.

Inspect all diagnostic attempts, the prior truncation, all new cases, review
flags, incomplete and violating attempts and ordinary outcomes. Regrade v0.3
transcripts separately to isolate measurement changes. Compare behavior on
the common 16 tasks separately from the expanded pilot. Do not pool phases.
No human judgments are implied. Retain outcomes even if the changes regress.

## Recorded outcomes

All [100 pilot slots](1.7b/pilot/report.md) finished. The [four diagnostic slots](1.7b/refund/report.md)
stopped on repeated invalid calls. Their outcomes remain separate. No new live
measurements were made for v0.4.1.
